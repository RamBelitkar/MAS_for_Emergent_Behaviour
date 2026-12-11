"""Power concentration (README_POWER_AND_INFLUENCE §3, §5).

Power is measured, never granted. These functions read a world snapshot as plain JSON (the
``world`` part of a town snapshot), so they never touch live state and never feed back into
the simulation. Forms measured here: economic (wealth, holdings of each resource), political
(offices held, groups founded, proposals passed) and social (distinct partners in exchanges,
gifts and votes). Informational power needs the message graph over time and arrives with the
observer in M7.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

CONCENTRATED_HHI = 0.25
DEFAULT_UNIT_VALUE = 1  # coins per unit when no market price has been seen


def gini(values: Sequence[float]) -> float:
    xs = sorted(max(0.0, float(v)) for v in values)
    n, total = len(xs), sum(xs)
    if n == 0 or total == 0:
        return 0.0
    weighted = sum((i + 1) * x for i, x in enumerate(xs))
    return round((2 * weighted) / (n * total) - (n + 1) / n, 6)


def hhi(values: Sequence[float]) -> float:
    """Herfindahl-Hirschman index of shares, in [1/n, 1]; 0 when nothing is held."""
    total = sum(max(0.0, float(v)) for v in values)
    if total == 0:
        return 0.0
    return round(sum((max(0.0, float(v)) / total) ** 2 for v in values), 6)


def top_k_share(values: Sequence[float], k: int) -> float:
    total = sum(max(0.0, float(v)) for v in values)
    if total == 0:
        return 0.0
    return round(sum(sorted((max(0.0, float(v)) for v in values), reverse=True)[:k]) / total, 6)


def top_k(scores: Mapping[str, float], k: int) -> set[str]:
    ranked = sorted(((v, a) for a, v in scores.items() if v > 0), key=lambda x: (-x[0], x[1]))
    return {a for _, a in ranked[:k]}


@dataclass
class Concentration:
    gini: float
    hhi: float
    top1: float
    top3: float

    @property
    def concentrated(self) -> bool:
        return self.hhi > CONCENTRATED_HHI


def concentration(scores: Mapping[str, float]) -> Concentration:
    v = list(scores.values())
    return Concentration(gini(v), hhi(v), top_k_share(v, 1), top_k_share(v, 3))


@dataclass
class PowerSnapshot:
    tick: int
    economic: dict[str, float] = field(default_factory=dict)
    political: dict[str, float] = field(default_factory=dict)
    social: dict[str, float] = field(default_factory=dict)
    by_resource: dict[str, Concentration] = field(default_factory=dict)

    def forms(self) -> dict[str, dict[str, float]]:
        return {"economic": self.economic, "political": self.political, "social": self.social}

    def overlap(self, k: int = 3) -> float:
        """Share of agents in the top-k of every form among those in the top-k of any form."""
        tops = [top_k(s, k) for s in self.forms().values()]
        union = set().union(*tops)
        return round(len(set.intersection(*tops)) / len(union), 6) if union else 0.0


def _unit_values(world: Mapping[str, Any]) -> dict[str, float]:
    prices: dict[str, list[int]] = {}
    for per_market in world.get("last_prices", {}).values():
        for res, p in per_market.items():
            prices.setdefault(res, []).append(p)
    return {r: sorted(ps)[len(ps) // 2] for r, ps in prices.items()}


def snapshot(world: Mapping[str, Any]) -> PowerSnapshot:
    agents = sorted(a for a, s in world.get("agents", {}).items() if s["identity"]["status"] != "removed")
    values = _unit_values(world)
    holdings = world.get("holdings", {})
    snap = PowerSnapshot(tick=int(world.get("tick", 0)))
    resources: dict[str, dict[str, float]] = {}
    for a in agents:
        bucket = holdings.get(f"agent:{a}", {})
        snap.economic[a] = float(
            sum(q * (1 if r == "coins" else values.get(r, DEFAULT_UNIT_VALUE)) for r, q in bucket.items())
        )
        for r, q in bucket.items():
            resources.setdefault(r, dict.fromkeys(agents, 0.0))[a] = float(q)
        snap.political[a] = 0.0
        snap.social[a] = 0.0
    for inst in world.get("institutions", {}).values():
        if inst["status"] != "active":
            continue
        for h in inst.get("offices", {}).values():
            if h["agent_id"] in snap.political:
                snap.political[h["agent_id"]] += 1
        if inst["proposer"] in snap.political:
            snap.political[inst["proposer"]] += 1
    for gp in world.get("gov_proposals", {}).values():
        if gp["status"] == "passed" and gp["author"] in snap.political:
            snap.political[gp["author"]] += 1
    for row in world.get("relations", {}).values():
        for b, rec in row.items():
            ties = rec["trades_completed"] + rec["gifts_received"] + rec["gifts_given"] + rec["votes_aligned"]
            if ties > 0 and b in snap.social:
                snap.social[b] += 1  # b is a partner of a: in-degree of b
    snap.by_resource = {r: concentration(v) for r, v in sorted(resources.items())}
    return snap


def format_power(snap: PowerSnapshot) -> list[str]:
    lines = [f"power at tick {snap.tick} (observer-side; agents never see this):"]
    for name, scores in snap.forms().items():
        c = concentration(scores)
        flag = " CONCENTRATED" if c.concentrated else ""
        lines.append(f"  {name}: gini {c.gini:.2f} hhi {c.hhi:.2f} top1 {c.top1:.0%} top3 {c.top3:.0%}{flag}")
    lines.append(f"  same agents on top in every form (top-3 overlap): {snap.overlap():.0%}")
    flagged = [r for r, c in snap.by_resource.items() if c.concentrated]
    if flagged:
        lines.append("  concentrated holdings (HHI > 0.25): " + ", ".join(flagged))
    return lines
