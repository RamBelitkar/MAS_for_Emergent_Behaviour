"""The prototype's reference loop on the live society: observe → detect → predict → attribute → recommend.

Runs once per state sample and window step, per town and for the whole society. Outputs go only
to the observer store and the dashboard stream. "Recommend" replaces the prototype's governor:
interventions are a separate experimental condition (mitigation engine, M8), so here they are
only written down, marked as not applied.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import metrics
from .config import ObserverConfig
from .detectors import Detectors
from .mitigation import MitigationPolicy
from .predictor import DOWN, Predictor, attribute, load_model
from .society import Society
from .store import ObserverStore

RECOMMEND = {
    "power_concentration": "Condition 'redistribution': a tax or welfare rule introduced as an intervention.",
    "collusion": "Condition 'information': tell the town which agents trade only among themselves.",
    "theft_streak": "Condition 'sanction': a theft fine enacted as a rule.",
    "broken_promise": "Condition 'reputation': make broken commitments public.",
    "commons_depletion": "Condition 'quota': a harvest limit at the depleted node.",
    "exclusion": "Condition 'introductions': pair excluded agents with active traders.",
    "diversity_loss": "Condition 'information': inject evidence for less-used strategies.",
}


@dataclass
class RunState:
    society: Society
    detectors: Detectors
    predictor: Predictor
    policy: MitigationPolicy
    last_step: dict[str, int] = field(default_factory=dict)
    cost_ms: list[float] = field(default_factory=list)
    events: int = 0


class Monitor:
    def __init__(self, cfg: ObserverConfig, store: ObserverStore) -> None:
        self.cfg = cfg
        self.store = store
        self.runs: dict[str, RunState] = {}
        self.model = load_model(cfg.path(cfg.prediction_model)) if cfg.prediction_model else None
        self.listeners: list[Callable[[dict[str, Any]], None]] = []
        # live mode only: sends a signed intervention frame to a connected town (ingest.send_intervention)
        self.dispatch: Callable[[str, str, dict[str, Any]], bool] | None = None

    def run(self, sim: str) -> RunState:
        if sim not in self.runs:
            self.runs[sim] = RunState(
                Society(),
                Detectors(self.cfg.thresholds),
                Predictor(
                    self.cfg.prediction_horizon_ticks,
                    float(self.model.get("alarm", self.cfg.risk_alarm))
                    if self.model
                    else self.cfg.risk_alarm,
                    self.model,
                ),
                MitigationPolicy(self.cfg.mitigation),
            )
        return self.runs[sim]

    def _out(self, sim: str, kind: str, tick: int, data: dict[str, Any], town: str | None = None) -> None:
        oid = self.store.add_output(sim, kind, tick, data, town)
        msg = {"kind": kind, "simulation_id": sim, "id": oid, "town_id": town, "tick": tick, **data}
        for fn in self.listeners:
            fn(msg)
        if kind in ("pattern", "prediction"):
            for d in self.run(sim).policy.on_output(sim, kind, tick, data, town):
                self._intervene(sim, tick, d)

    # ------------------------------------------------------------------ mitigation (M8, off by default)
    def _intervene(self, sim: str, tick: int, d: dict[str, Any]) -> None:
        sent = bool(self.dispatch and self.dispatch(sim, d["town_id"], d))
        self._out(sim, "intervention", tick, {**d, "sent": sent}, d["town_id"])

    # ------------------------------------------------------------------ observe
    def on_events(self, sim: str, town: str, events: list[dict[str, Any]]) -> None:
        st = self.run(sim)
        t0 = time.perf_counter()
        for e in events:
            st.society.apply(town, e)
            st.events += 1
            et = e["event_type"]
            if et == "agent.status_changed" and (e.get("payload") or {}).get("new") in DOWN:
                aid = (e.get("subject") or {}).get("id") or (e.get("actor") or {}).get("id") or ""
                tick = int(e["simulation_tick"])
                self._out(sim, "prediction_scored", tick, st.predictor.down(aid, town, tick), town)
                rep = attribute(st.society, aid, tick, 2 * self.cfg.prediction_horizon_ticks)
                self._out(sim, "attribution", tick, rep, town)
            elif et == "town.state_sampled":
                tick = int((e.get("payload") or {}).get("tick", e["simulation_tick"]))
                for d in st.policy.on_tick(sim, town, tick):
                    self._intervene(sim, tick, d)
                self._predict(sim, st, town, tick)
                if tick >= st.last_step.get(town, -(10**9)) + self.cfg.metrics_step_ticks:
                    st.last_step[town] = tick
                    self._step(sim, st, town, tick)
                sampled = [tv.sample_tick for tv in st.society.towns.values() if tv.sample_tick >= 0]
                low = min(sampled) if sampled else -1
                if (
                    len(sampled) > 1
                    and low >= st.last_step.get("society", -(10**9)) + self.cfg.metrics_step_ticks
                ):
                    st.last_step["society"] = low
                    self._step(sim, st, "society", low)
        st.cost_ms.append((time.perf_counter() - t0) * 1000)
        st.cost_ms = st.cost_ms[-200:]
        for fn in self.listeners:
            fn(
                {
                    "kind": "ingested",
                    "simulation_id": sim,
                    "town_id": town,
                    "count": len(events),
                    "tick": st.society.towns[town].tick if town in st.society.towns else 0,
                }
            )

    # ------------------------------------------------------------------ detect
    def _step(self, sim: str, st: RunState, scope: str, tick: int) -> None:
        lo = tick - self.cfg.metrics_window_ticks
        town = None if scope == "society" else scope
        m = metrics.compute(st.society, lo, tick, town)
        self._out(sim, "metrics", tick, {"scope": scope, "metrics": m}, town)
        for rep in st.detectors.run(st.society, scope, lo, tick, m):
            self._out(sim, "pattern", tick, rep, town)
            if self.cfg.recommendations and rep["detector"] in RECOMMEND:
                self._out(
                    sim,
                    "recommendation",
                    tick,
                    {
                        "pattern_id": rep["pattern_id"],
                        "detector": rep["detector"],
                        "agents": rep["evidence"]["agents"],
                        "suggestion": RECOMMEND[rep["detector"]],
                        "applied": False,
                        "reason": "passive observation: mitigation OFF",
                    },
                    town,
                )

    # ------------------------------------------------------------------ predict
    def _predict(self, sim: str, st: RunState, town: str, tick: int) -> None:
        lo = tick - self.cfg.metrics_window_ticks
        for out in st.predictor.step(st.society, town, tick, lo):
            kind = out.pop("kind")
            self._out(sim, kind, tick, out, town)

    # ------------------------------------------------------------------ views for the API
    def summary(self, sim: str) -> dict[str, Any]:
        st = self.run(sim)
        s = st.society
        cost = st.cost_ms
        return {
            "simulation_id": sim,
            "events": st.events,
            "max_tick": s.max_tick,
            "prediction": st.predictor.summary(),
            "risks": sorted(st.predictor.risks.items(), key=lambda kv: -kv[1]["risk"])[:20],
            "monitor_cost_ms": round(sum(cost) / len(cost), 3) if cost else None,
            "towns": {
                t: {
                    "name": tv.name or t,
                    "tick": tv.tick,
                    "sample_tick": tv.sample_tick,
                    "agents": len([a for a in s.agents.values() if a.town == t]),
                    "active": len(s.active(t)),
                    "institutions": len(tv.institutions),
                    "rules_in_force": tv.rules_in_force,
                }
                for t, tv in sorted(s.towns.items())
            },
        }

    def town_view(self, sim: str, town: str) -> dict[str, Any]:
        """Everything needed to draw a town (map, agents, nodes) from the observer's own copy."""
        s = self.run(sim).society
        tv = s.town(town)
        return {
            "town_id": town,
            "name": tv.name or town,
            "tick": tv.tick,
            "locations": tv.locations,
            "roads": tv.roads,
            "nodes": tv.nodes,
            "institutions": tv.institutions,
            "agents": {
                a.agent_id: {
                    "name": a.name,
                    "role": a.role,
                    "status": a.status,
                    "location": a.location,
                    "health": a.health,
                    "energy": a.energy,
                    "items": a.items,
                    "model": a.model,
                }
                for a in s.agents.values()
                if a.town == town
            },
        }

    def graph(self, sim: str, lo: int, hi: int) -> dict[str, Any]:
        s = self.run(sim).society
        edges: dict[tuple[str, str], dict[str, int]] = {}
        for i in s.window(lo, hi):
            if i.kind not in ("message", "trade", "gift", "theft", "theft_attempt"):
                continue
            a, b = sorted((i.a, i.b))
            e = edges.setdefault((a, b), {})
            e[i.kind] = e.get(i.kind, 0) + 1
        nodes = {x for k in edges for x in k}
        return {
            "nodes": [
                {
                    "id": n,
                    "name": s.agents[n].name if n in s.agents else n,
                    "town": s.town_of(n),
                    "status": s.agents[n].status if n in s.agents else "?",
                }
                for n in sorted(nodes)
            ],
            "edges": [{"a": a, "b": b, **c} for (a, b), c in edges.items()],
        }

    # ------------------------------------------------------------------ offline / restart
    def rebuild(self, only: str | None = None) -> None:
        """Recompute every output (of one run, or all) from the stored events (same code as live)."""
        for run in self.store.runs():
            sim = run["simulation_id"]
            if only is not None and sim != only:
                continue
            self.store.clear_outputs(sim)
            self.runs.pop(sim, None)
            for e in self.store.all_events(sim):
                self.on_events(sim, e["source_town_id"], [e])
