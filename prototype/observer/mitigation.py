"""Observer-side mitigation policy (README_MITIGATION_ENGINE §4-5). OFF unless ``mitigation.enabled``.

Triggers come from the observer's own outputs (detector reports, predictions) or a fixed tick
(``schedule``). Each rule has a cooldown per town and a cap per run. A decision is always written
to the store (kind ``intervention``); it is sent to the town over the authenticated observer link
only when a dispatcher is attached (live mode), never while outputs are recomputed offline. The
town applies it only if its own config allows the type (the second half of the double opt-in).
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

from mas.contracts.config import MitigationPolicyRule, ObserverMitigation


def _slug(x: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", x)[:20]


class MitigationPolicy:
    def __init__(self, cfg: ObserverMitigation) -> None:
        self.cfg = cfg
        self.rules: list[tuple[str, MitigationPolicyRule]] = [
            (r.id or f"rule-{i + 1}", r) for i, r in enumerate(cfg.policy)
        ]
        self.fired: Counter[str] = Counter()
        self.last: dict[tuple[str, str], int] = {}
        self.matches: dict[tuple[str, str], int] = defaultdict(int)

    @property
    def enabled(self) -> bool:
        return self.cfg.enabled and bool(self.rules)

    def _fire(
        self, sim: str, rid: str, rule: MitigationPolicyRule, town: str, tick: int, why: dict[str, Any]
    ) -> dict[str, Any] | None:
        if self.fired[rid] >= rule.max_per_run:
            return None
        last = self.last.get((rid, town))
        if last is not None and tick - last < rule.cooldown_ticks:
            return None
        self.fired[rid] += 1
        self.last[(rid, town)] = tick
        self.matches[(rid, town)] = 0
        a = rule.action
        return {
            "intervention_id": f"iv-{_slug(rid)}-{_slug(town)}-{tick}",
            "town_id": town,
            "intervention_type": a.type,
            "policy_rule": rid,
            "trigger": {"kind": rule.trigger.kind, "tick": tick, **why},
            "parameters": {
                **a.parameters,
                **({"scope": a.scope} if a.scope else {}),
                **({"rule": a.rule} if a.rule else {}),
                **({"duration_ticks": a.duration_ticks} if a.duration_ticks else {}),
            },
        }

    def on_output(
        self, sim: str, kind: str, tick: int, data: dict[str, Any], town: str | None
    ) -> list[dict[str, Any]]:
        """A detector report or prediction was written; returns the interventions it triggers."""
        if not self.enabled or town is None:
            return []
        out = []
        for rid, rule in self.rules:
            t = rule.trigger
            hit = False
            why: dict[str, Any] = {}
            if t.kind == "detector" and kind == "pattern" and data.get("detector") == t.detector:
                hit = float(data.get("confidence", 0)) >= (t.min_confidence or 0)
                why = {"pattern_id": data.get("pattern_id"), "detector": t.detector}
            elif t.kind == "prediction" and kind == "prediction" and data.get("target") == t.target:
                hit = float(data.get("probability", 0)) >= (t.probability or 0)
                why = {"target": t.target, "probability": data.get("probability")}
            if not hit:
                continue
            self.matches[(rid, town)] += 1
            if self.matches[(rid, town)] >= t.sustained_steps:
                d = self._fire(sim, rid, rule, town, tick, why)
                if d:
                    out.append(d)
        return out

    def on_tick(self, sim: str, town: str, tick: int) -> list[dict[str, Any]]:
        """A state sample of ``town`` at ``tick``: fixed-schedule rules."""
        if not self.enabled:
            return []
        out = []
        for rid, rule in self.rules:
            t = rule.trigger
            if (
                t.kind == "schedule"
                and t.tick is not None
                and tick >= t.tick
                and (rid, town) not in self.last
            ):
                d = self._fire(sim, rid, rule, town, tick, {"scheduled_tick": t.tick})
                if d:
                    out.append(d)
        return out
