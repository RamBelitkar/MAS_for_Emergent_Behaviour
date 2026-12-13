"""Windowed metrics per town and for the whole society (README_EMERGENCE_METRICS).

All are descriptive numbers computed from the derived society state. ``compute`` returns a flat
dict so every metric becomes a time series in the store and the dashboard.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from statistics import median, pstdev
from typing import Any

from .society import Interaction, Society

COOPERATIVE = {"trade", "gift"}
SOCIAL = COOPERATIVE | {"trade_rejected", "theft", "theft_attempt", "sanction"}
TIE_KINDS = {"message", "trade", "gift"}


def gini(values: list[float]) -> float:
    v = sorted(max(0.0, x) for x in values)
    n, total = len(v), sum(v)
    if n == 0 or total == 0:
        return 0.0
    cum = sum((i + 1) * x for i, x in enumerate(v))
    return (2 * cum) / (n * total) - (n + 1) / n


def hhi(values: list[float]) -> float:
    total = sum(values)
    return sum((x / total) ** 2 for x in values) if total > 0 else 0.0


def entropy(counts: list[int]) -> float:
    """Normalised Shannon entropy in [0, 1] (0 = one category)."""
    total = sum(counts)
    k = sum(1 for c in counts if c > 0)
    if total == 0 or k <= 1:
        return 0.0
    h = -sum(c / total * math.log(c / total) for c in counts if c > 0)
    return h / math.log(k) if k > 1 else 0.0


def graph(inter: list[Interaction], nodes: set[str]) -> dict[str, set[str]]:
    adj: dict[str, set[str]] = {n: set() for n in nodes}
    for i in inter:
        if i.kind in TIE_KINDS and i.a in adj and i.b in adj:
            adj[i.a].add(i.b)
            adj[i.b].add(i.a)
    return adj


def network(adj: dict[str, set[str]]) -> dict[str, float]:
    n = len(adj)
    if n < 2:
        return {"density": 0.0, "clustering": 0.0, "degree_centralisation": 0.0, "isolates_share": 0.0}
    deg = {k: len(v) for k, v in adj.items()}
    edges = sum(deg.values()) / 2
    cc = []
    for _v, nb in adj.items():
        k = len(nb)
        if k < 2:
            cc.append(0.0)
            continue
        links = sum(1 for a in nb for b in nb if a < b and b in adj[a])
        cc.append(links / (k * (k - 1) / 2))
    dmax = max(deg.values())
    cent = sum(dmax - d for d in deg.values()) / ((n - 1) * (n - 2)) if n > 2 else 0.0
    return {
        "density": edges / (n * (n - 1) / 2),
        "clustering": sum(cc) / n,
        "degree_centralisation": cent,
        "isolates_share": sum(1 for d in deg.values() if d == 0) / n,
    }


def reciprocity(inter: list[Interaction]) -> float:
    directed = {(i.a, i.b) for i in inter if i.kind in ("message", "gift")}
    if not directed:
        return 0.0
    return sum(1 for a, b in directed if (b, a) in directed) / len(directed)


def compute(s: Society, lo: int, hi: int, town: str | None) -> dict[str, Any]:
    """Metrics for ticks (lo, hi], for one town or (town=None) the society."""
    agents = s.active(town)
    everyone = [a for a in s.agents.values() if town is None or a.town == town]
    ids = {a.agent_id for a in agents}
    inter = s.window(lo, hi, town)
    m: dict[str, Any] = {}
    m["agents_active"] = len(agents)
    m["agents_down"] = sum(1 for a in everyone if a.status in ("incapacitated", "dead"))
    m["mean_health"] = sum(a.health for a in agents) / len(agents) if agents else 0.0

    wealth = {a.agent_id: s.wealth(a) for a in agents}
    m["gini_wealth"] = gini(list(wealth.values()))
    total = sum(wealth.values())
    m["top1_share"] = max(wealth.values()) / total if total > 0 else 0.0
    m["top1_agent"] = max(wealth, key=lambda k: wealth[k]) if wealth else None
    best_r, best_h, best_holder, best_share = None, 0.0, None, 0.0
    resources = {r for a in agents for r in a.items}
    for r in sorted(resources):
        held = {a.agent_id: float(a.items.get(r, 0)) for a in agents}
        tot = sum(held.values())
        if tot < max(5, len(agents)):  # too little of it to speak of concentration
            continue
        if total > 0 and tot * s.price(town or agents[0].town, r) < 0.1 * total:
            continue  # a minor good: holding most of it is not power
        h = hhi(list(held.values()))
        if h > best_h:
            top = max(held, key=lambda k: held[k])
            best_r, best_h, best_holder, best_share = r, h, top, held[top] / tot
    m["hhi_max"] = best_h
    m["hhi_resource"] = best_r
    m["hhi_holder"] = best_holder
    m["hhi_holder_share"] = best_share

    kinds = Counter(i.kind for i in inter)
    social = sum(kinds[k] for k in SOCIAL)
    m["cooperation_rate"] = sum(kinds[k] for k in COOPERATIVE) / social if social else 0.0
    m["social_actions"] = social
    m["trades"] = kinds["trade"]
    m["messages"] = kinds["message"]
    m["thefts"] = kinds["theft"] + kinds["theft_attempt"]
    m["reciprocity"] = reciprocity(inter)
    net = network(graph(inter, ids))
    m.update(net)
    if town is None:
        ties = [i for i in inter if i.kind in TIE_KINDS]
        m["cross_town_tie_share"] = sum(1 for i in ties if i.town_a != i.town_b) / len(ties) if ties else 0.0
    # messages on cross-town channels (board posts reach no single agent, so they are not ties)
    m["cross_town_messages"] = sum(
        1
        for tick, tw, ch in s.channels
        if lo < tick <= hi and (town is None or tw == town) and ch.startswith("cross_town")
    )

    # strategy diversity: entropy of the agents' dominant action types
    per_agent: dict[str, Counter[str]] = defaultdict(Counter)
    for tick, tw, aid, act, _t in s.actions:
        if lo < tick <= hi and (town is None or tw == town) and aid in ids:
            per_agent[aid][act] += 1
    dominant = Counter(c.most_common(1)[0][0] for c in per_agent.values() if c)
    m["strategy_entropy"] = entropy(list(dominant.values()))
    m["strategies"] = len(dominant)

    # division of labour: 1 - mean normalised entropy of each producer's output mix
    prod: dict[str, Counter[str]] = defaultdict(Counter)
    for tick, tw, aid, r, q in s.production:
        if lo < tick <= hi and (town is None or tw == town):
            prod[aid][r] += q
    producers = {a: c for a, c in prod.items() if sum(c.values()) >= 3}
    all_r = {r for c in producers.values() for r in c}
    if producers and len(all_r) > 1:
        ents = []
        for c in producers.values():
            counts = list(c.values())
            tot = sum(counts)
            h = -sum(x / tot * math.log(x / tot) for x in counts if x > 0)
            ents.append(h / math.log(len(all_r)))
        m["dol_index"] = 1 - sum(ents) / len(ents)
    else:
        m["dol_index"] = 0.0
    m["producers"] = len(producers)

    # price convention: coefficient of variation of fill prices per resource
    prices: dict[str, list[int]] = defaultdict(list)
    for tick, tw, r, price in s.fills:
        if lo < tick <= hi and (town is None or tw == town):
            prices[r].append(price)
    cvs = {r: pstdev(v) / (sum(v) / len(v)) for r, v in prices.items() if len(v) >= 2 and sum(v) > 0}
    m["price_cv_min"] = min(cvs.values()) if cvs else None
    m["price_fills"] = sum(len(v) for v in prices.values())

    made = [c for c in s.commitments if lo < c[0] <= hi]
    kept = sum(1 for c in made if c[1] == "fulfilled")
    broken = sum(1 for c in made if c[1] == "broken")
    m["commitment_reliability"] = kept / (kept + broken) if kept + broken else None

    towns = [s.towns[town]] if town else list(s.towns.values())
    m["institutions_active"] = sum(
        1 for tv in towns for i in tv.institutions.values() if i.get("status") == "active"
    )
    m["rules_in_force"] = sum(tv.rules_in_force for tv in towns)
    degs = [len(v) for v in graph(inter, ids).values()]
    m["median_degree"] = median(degs) if degs else 0.0
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in m.items()}
