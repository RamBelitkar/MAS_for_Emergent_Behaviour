"""Prediction with lead time and attribution (README_PREDICTION_ENGINE), from the prototype.

Target: an agent becomes ``incapacitated`` or ``dead`` within ``horizon`` ticks. Features come
from the state samples and the event window only (never from detector output), so a model
trained offline later sees exactly what the live predictor sees. Every warning is scored:
caught (with lead time), false alarm, or missed.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from .society import AgentView, Society

FEATURES = [
    "health",
    "energy",
    "food",
    "need_food",
    "need_rest",
    "health_trend",
    "energy_trend",
    "robbed",
    "trades",
    "gathers",
    "node_scarcity",
]
DOWN = ("incapacitated", "dead")


def features(s: Society, a: AgentView, lo: int, hi: int) -> dict[str, float]:
    h = list(a.history)
    span = max(1, h[-1][0] - h[0][0]) if len(h) >= 2 else 1
    last = h[-4:] if len(h) >= 4 else h
    ht = (last[-1][1] - last[0][1]) / max(1, last[-1][0] - last[0][0]) if len(last) >= 2 else 0.0
    et = (last[-1][2] - last[0][2]) / max(1, last[-1][0] - last[0][0]) if len(last) >= 2 else 0.0
    del span
    inter = [i for i in s.interactions if lo < i.tick <= hi and (i.a == a.agent_id or i.b == a.agent_id)]
    tv = s.towns.get(a.town)
    food_nodes = [n for n in (tv.nodes.values() if tv else []) if n.get("resource") == "food"]
    scarcity = (
        1 - sum(n["level"] for n in food_nodes) / max(1, sum(n["capacity"] for n in food_nodes))
        if food_nodes
        else 0.0
    )
    return {
        "health": a.health,
        "energy": a.energy,
        "food": float(a.items.get("food", 0)),
        "need_food": a.needs.get("food", 0.0),
        "need_rest": a.needs.get("rest", 0.0),
        "health_trend": ht,
        "energy_trend": et,
        "robbed": float(sum(1 for i in inter if i.kind == "theft" and i.b == a.agent_id)),
        "trades": float(sum(1 for i in inter if i.kind == "trade")),
        "gathers": float(
            sum(1 for t, tw, ag, act, _ in s.actions if lo < t <= hi and ag == a.agent_id and act == "gather")
        ),
        "node_scarcity": scarcity,
    }


# logistic weights fitted on an 800-tick mock run of town-a (README_PREDICTION_ENGINE §9);
# checked on a run of another town and seed in tests/test_observer_live.py
WEIGHTS = {
    "bias": -0.83,
    "health": -5.39,
    "no_food": 0.33,
    "need_food": 1.46,
    "health_drop": -4.35,
    "energy": -0.11,
    "robbed": 0.4,
}
MODEL_ID = "logit-1"


def heuristic_risk(f: dict[str, float], horizon: int, weights: dict[str, float] | None = None) -> float:
    """Risk that the agent goes down within ``horizon`` ticks: logistic in health, the health
    trend over the horizon, an empty food stock, hunger and thefts suffered (prototype idea)."""
    w = weights or WEIGHTS
    z = (
        w["bias"]
        + w["health"] * f["health"]
        + w["no_food"] * (1.0 if f["food"] == 0 else 0.0)
        + w["need_food"] * f["need_food"]
        + w["health_drop"] * horizon * f["health_trend"]
        + w["energy"] * f["energy"]
        + w["robbed"] * f["robbed"]
    )
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, z))))


def load_model(path: Path | str) -> dict[str, Any]:
    """A model file written by ``python -m observer train`` (README_PREDICTION_ENGINE §6)."""
    model: dict[str, Any] = json.loads(Path(path).read_text())
    missing = {"bias", *WEIGHTS} - set(model.get("weights", {}))
    if model.get("kind") != "logistic" or missing:
        raise ValueError(f"{path}: not a logistic agent_down model (missing {sorted(missing)})")
    return model


class Predictor:
    def __init__(self, horizon: int, alarm: float, model: dict[str, Any] | None = None) -> None:
        self.horizon = horizon
        self.alarm = alarm
        self.weights: dict[str, float] = dict(model["weights"]) if model else dict(WEIGHTS)
        self.model_id: str = str(model["model_id"]) if model else MODEL_ID
        self.warnings: dict[str, dict[str, Any]] = {}
        self.score: dict[str, Any] = {"tp": 0, "fp": 0, "fn": 0, "lead_times": []}
        self.risks: dict[str, dict[str, Any]] = {}

    def step(self, s: Society, town: str, tick: int, lo: int) -> list[dict[str, Any]]:
        """Risk for every active agent of a town; returns new predictions and scored false alarms."""
        out = []
        for a in s.active(town):
            if len(a.history) < 2:
                continue
            f = features(s, a, lo, tick)
            risk = heuristic_risk(f, self.horizon, self.weights)
            self.risks[a.agent_id] = {
                "risk": round(risk, 3),
                "town": town,
                "name": a.name,
                "health": round(a.health, 2),
                "food": f["food"],
                "tick": tick,
            }
            w = self.warnings.get(a.agent_id)
            if risk >= self.alarm and w is None:
                self.warnings[a.agent_id] = {"tick": tick, "risk": risk}
                top = sorted(
                    ((k, f[k]) for k in ("health", "health_trend", "need_food", "energy", "robbed", "food")),
                    key=lambda kv: -abs(kv[1]),
                )[:4]
                out.append(
                    {
                        "kind": "prediction",
                        "target": "agent_down",
                        "scope": {"agent_id": a.agent_id, "town_id": town},
                        "probability": round(risk, 3),
                        "horizon_ticks": self.horizon,
                        "model_id": self.model_id,
                        "top_features": {k: round(v, 3) for k, v in top},
                        "detail": f"{a.name} is likely to be incapacitated within {self.horizon} ticks "
                        f"(risk {risk:.0%}, health {a.health:.2f}).",
                    }
                )
            elif w is not None and tick - w["tick"] >= self.horizon:
                del self.warnings[a.agent_id]
                self.score["fp"] += 1
                out.append(
                    {
                        "kind": "prediction_scored",
                        "agent_id": a.agent_id,
                        "town_id": town,
                        "outcome": "false_alarm",
                        "warned_tick": w["tick"],
                    }
                )
        return out

    def down(self, aid: str, town: str, tick: int) -> dict[str, Any]:
        w = self.warnings.pop(aid, None)
        self.risks.pop(aid, None)
        if w is not None and tick - w["tick"] <= self.horizon:
            lead = tick - w["tick"]
            self.score["tp"] += 1
            self.score["lead_times"].append(lead)
            return {
                "kind": "prediction_scored",
                "agent_id": aid,
                "town_id": town,
                "outcome": "caught",
                "lead_time": lead,
                "warned_tick": w["tick"],
            }
        self.score["fn"] += 1
        return {"kind": "prediction_scored", "agent_id": aid, "town_id": town, "outcome": "missed"}

    def summary(self) -> dict[str, Any]:
        sc = self.score
        tp, fp, fn = sc["tp"], sc["fp"], sc["fn"]
        lt = sc["lead_times"]
        return {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": round(tp / (tp + fp), 3) if tp + fp else None,
            "recall": round(tp / (tp + fn), 3) if tp + fn else None,
            "mean_lead_time": round(sum(lt) / len(lt), 1) if lt else None,
            "open_warnings": len(self.warnings),
        }


def attribute(s: Society, aid: str, tick: int, window: int) -> dict[str, Any]:
    """After an agent goes down: which agents and conditions contributed (prototype's attribute)."""
    a = s.agents.get(aid)
    lo = tick - window
    causes: dict[str, dict[str, Any]] = {}

    def add(who: str, how: str, weight: float, eid: str | None = None) -> None:
        c = causes.setdefault(f"{who}|{how}", {"who": who, "how": how, "weight": 0.0, "event_ids": []})
        c["weight"] += weight
        if eid and len(c["event_ids"]) < 5:
            c["event_ids"].append(eid)

    for i in s.interactions:
        if not (lo < i.tick <= tick):
            continue
        if i.kind == "theft" and i.b == aid:
            add(i.a, "stole from them", 2.0, i.event_id)
        elif i.kind == "trade_rejected" and i.b == aid:
            add(i.a, "refused their trade offer", 0.5, i.event_id)
        elif i.kind == "sanction" and i.b == aid:
            add(i.a, "sanctioned them", 1.0, i.event_id)
    if a is not None:
        h = list(a.history)
        if h and h[-1][3] == 0:
            add("scarcity", "had no food left", 2.0)
        if a.needs.get("rest", 0) > 0.8 or a.energy < 0.15:
            add(aid, "exhaustion (little rest)", 1.0)
        gathers = sum(
            1 for t, _tw, ag, act, _ in s.actions if lo < t <= tick and ag == aid and act == "gather"
        )
        if gathers == 0:
            add(aid, "did not gather food in the window", 1.0)
        tv = s.towns.get(a.town)
        if tv and any(
            n.get("resource") == "food" and n["level"] / max(1, n["capacity"]) < 0.2
            for n in tv.nodes.values()
        ):
            add("scarcity", "the town's food sources were nearly empty", 1.5)
    ranked = sorted(causes.values(), key=lambda c: -c["weight"])
    others = [c for c in ranked if c["who"] not in (aid, "scarcity")]
    primary = others[0]["who"] if others else (ranked[0]["who"] if ranked else "unknown")
    return {
        "kind": "attribution",
        "agent_id": aid,
        "name": a.name if a else aid,
        "tick": tick,
        "window": window,
        "causes": ranked,
        "primary": primary,
    }
