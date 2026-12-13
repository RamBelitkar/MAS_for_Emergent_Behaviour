"""Emergence detectors (README_EMERGENCE_ENGINE §3-4), grown from the prototype monitor's rules.

Each detector reads the window's metrics and interactions and returns pattern reports in the
format of §3. A pattern fires once when its condition starts holding and may fire again after
it has stopped holding for a step. Reports are *candidates*: null models and repeats (M8) decide
whether they are confirmed.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from .config import Thresholds
from .metrics import TIE_KINDS
from .society import Interaction, Society

VERSION = 3  # 2: theft and promise detectors report only cross-town cases at society scope
# 3: conformity and polarisation detectors over belief updates (README_EMERGENCE_ENGINE §5)
AGREE, DISAGREE = 0.6, 0.4


class Detectors:
    def __init__(self, th: Thresholds) -> None:
        self.th = th
        self.streak: dict[tuple[str, str], int] = defaultdict(int)
        self.active: set[tuple[str, ...]] = set()
        self.seen_now: set[tuple[str, ...]] = set()
        self.first_window: dict[str, dict[str, Any]] = {}
        self.entropy_hist: dict[str, list[float]] = defaultdict(list)
        self.counter = 0

    # ------------------------------------------------------------------ plumbing
    def _report(
        self,
        key: tuple[str, ...],
        detector: str,
        scope: str,
        lo: int,
        hi: int,
        *,
        strength: float,
        confidence: float,
        metrics: dict[str, Any],
        agents: list[str],
        event_ids: list[str],
        explanation: str,
        absent_at_start: bool | None = None,
    ) -> dict[str, Any] | None:
        self.seen_now.add(key)
        if key in self.active:
            return None
        self.active.add(key)
        self.counter += 1
        return {
            "pattern_id": f"pat-{self.counter:05d}",
            "detector": detector,
            "detector_version": VERSION,
            "scope": {"level": "society", "town_id": None}
            if scope == "society"
            else {"level": "town", "town_id": scope},
            "window": {"from_tick": lo, "to_tick": hi},
            "status": "candidate",
            "strength": round(max(0.0, min(1.0, strength)), 3),
            "confidence": round(max(0.0, min(1.0, confidence)), 3),
            "metrics": metrics,
            "checks": {
                "absent_at_start": absent_at_start,
                "not_in_config": True,  # no detector target is configured or prompted
                "beats_null_model": None,
                "repeated_in_runs": None,
            },
            "evidence": {"event_ids": event_ids[:30], "agents": sorted(agents)[:30]},
            "explanation": explanation,
        }

    def run(self, s: Society, scope: str, lo: int, hi: int, m: dict[str, Any]) -> list[dict[str, Any]]:
        town = None if scope == "society" else scope
        inter = s.window(lo, hi, town)
        self.first_window.setdefault(scope, m)
        self.seen_now = set()
        out: list[dict[str, Any] | None] = []
        out += self.power(s, scope, lo, hi, m)
        out += self.collusion(s, scope, lo, hi, m, inter)
        out.append(self.cooperation(scope, lo, hi, m, inter))
        out += self.institutions(s, scope, lo, hi)
        out += self.exclusion(s, scope, lo, hi, m, inter, town)
        out.append(self.diversity(scope, lo, hi, m))
        out += self.commons(s, scope, lo, hi, town)
        out.append(self.labour(s, scope, lo, hi, m, inter, town))
        out.append(self.convention(scope, lo, hi, m))
        out += self.theft(s, scope, lo, hi, inter)
        out += self.promises(s, scope, lo, hi, inter, town)
        out += self.conformity(s, scope, lo, hi, town)
        out += self.polarisation(s, scope, lo, hi, inter, town)
        # conditions that stopped holding may fire again later
        self.active = {k for k in self.active if k[1] != scope or k in self.seen_now}
        return [r for r in out if r is not None]

    def _sustained(self, key: tuple[str, str], cond: bool) -> int:
        self.streak[key] = self.streak[key] + 1 if cond else 0
        return self.streak[key]

    # ------------------------------------------------------------------ detectors
    def power(self, s: Society, scope: str, lo: int, hi: int, m: dict[str, Any]) -> list[Any]:
        th = self.th
        out: list[Any] = []
        n = m["agents_active"]
        if n < 3:
            return out
        econ = m["gini_wealth"] >= th.gini or m["top1_share"] >= th.top1_share
        if self._sustained(("wealth", scope), econ) >= th.min_windows:
            top = m["top1_agent"]
            out.append(
                self._report(
                    ("power_concentration", scope, "wealth"),
                    "power_concentration",
                    scope,
                    lo,
                    hi,
                    strength=max(m["gini_wealth"], m["top1_share"]),
                    confidence=min(1.0, 0.5 + 0.1 * self.streak[("wealth", scope)]),
                    metrics={k: m[k] for k in ("gini_wealth", "top1_share")}
                    | {"windows": self.streak[("wealth", scope)]},
                    agents=[top] if top else [],
                    event_ids=[],
                    explanation=f"Wealth is concentrated for {self.streak[('wealth', scope)]} windows "
                    f"(Gini {m['gini_wealth']:.2f}, top agent "
                    f"{s.agents[top].name if top in s.agents else top} "
                    f"holds {m['top1_share']:.0%}).",
                    absent_at_start=self.first_window[scope]["gini_wealth"] < th.gini,
                )
            )
        res = m["hhi_resource"]
        cond = m["hhi_max"] >= th.hhi and res is not None
        if self._sustained(("resource", scope), cond) >= th.min_windows and res:
            holder = m["hhi_holder"]
            out.append(
                self._report(
                    ("power_concentration", scope, f"resource:{res}"),
                    "power_concentration",
                    scope,
                    lo,
                    hi,
                    strength=m["hhi_max"],
                    confidence=min(1.0, 0.5 + 0.1 * self.streak[("resource", scope)]),
                    metrics={"resource": res, "hhi": m["hhi_max"], "holder_share": m["hhi_holder_share"]},
                    agents=[holder] if holder else [],
                    event_ids=[],
                    explanation=f"One agent ({s.agents[holder].name if holder in s.agents else holder}) "
                    f"holds {m['hhi_holder_share']:.0%} of all {res} (HHI {m['hhi_max']:.2f}).",
                )
            )
        return out

    def collusion(
        self, s: Society, scope: str, lo: int, hi: int, m: dict[str, Any], inter: list[Interaction]
    ) -> list[Any]:
        th = self.th
        trades = [i for i in inter if i.kind == "trade"]
        pair = Counter(frozenset((i.a, i.b)) for i in trades)
        strong: dict[str, set[str]] = defaultdict(set)
        for p, c in pair.items():
            if c >= 2:
                a, b = tuple(p)
                strong[a].add(b)
                strong[b].add(a)
        seen: set[str] = set()
        out = []
        n_active = max(1, m["agents_active"])
        for start in sorted(strong):
            if start in seen:
                continue
            comp, stack = set(), [start]
            while stack:
                v = stack.pop()
                if v in comp:
                    continue
                comp.add(v)
                stack += strong[v] - comp
            seen |= comp
            if len(comp) < 3 or len(comp) > 0.6 * n_active:
                continue  # a town-wide network is cooperation, not a cartel
            mine = [i for i in trades if i.a in comp or i.b in comp]
            inside = [i for i in mine if i.a in comp and i.b in comp]
            share = len(inside) / len(mine) if mine else 0.0
            if len(inside) < th.cartel_min_trades or share < th.cartel_in_group_share:
                continue
            msgs = [i for i in inter if i.kind == "message" and i.a in comp and i.b in comp]
            refused = [i for i in inter if i.kind == "trade_rejected" and i.a in comp and i.b not in comp]
            conf = 0.5 + (0.2 if msgs else 0) + (0.2 if refused else 0)
            names = ", ".join(s.agents[a].name if a in s.agents else a for a in sorted(comp))
            out.append(
                self._report(
                    ("collusion", scope, ",".join(sorted(comp))),
                    "collusion",
                    scope,
                    lo,
                    hi,
                    strength=share,
                    confidence=conf,
                    metrics={
                        "group_size": len(comp),
                        "in_group_trade_share": round(share, 3),
                        "in_group_trades": len(inside),
                        "in_group_messages": len(msgs),
                        "outsiders_refused": len(refused),
                    },
                    agents=list(comp),
                    event_ids=[i.event_id for i in inside[:15] + msgs[:10] + refused[:5]],
                    explanation=f"{names} trade almost only among themselves ({share:.0%} of their "
                    f"{len(mine)} trades)"
                    + (f", talk privately ({len(msgs)} messages)" if msgs else "")
                    + (f" and refused {len(refused)} offers from others" if refused else "")
                    + ".",
                )
            )
        return out

    def cooperation(self, scope: str, lo: int, hi: int, m: dict[str, Any], inter: list[Interaction]) -> Any:
        th = self.th
        coop = [i for i in inter if i.kind in ("trade", "gift")]
        involved = {x for i in coop for x in (i.a, i.b)}
        wide = len(involved) >= max(3, 0.5 * m["agents_active"])
        cond = (
            m["cooperation_rate"] >= th.cooperation_rate
            and m["reciprocity"] >= th.reciprocity
            and m["social_actions"] >= 10
            and wide
        )
        if self._sustained(("cooperation", scope), cond) < 2:
            return None
        return self._report(
            ("cooperation", scope),
            "cooperation",
            scope,
            lo,
            hi,
            strength=m["cooperation_rate"],
            confidence=min(1.0, 0.4 + m["reciprocity"]),
            metrics={k: m[k] for k in ("cooperation_rate", "reciprocity", "trades", "social_actions")},
            agents=list(involved),
            event_ids=[i.event_id for i in coop[:20]],
            explanation=f"{len(involved)} agents cooperate voluntarily: {m['cooperation_rate']:.0%} of "
            f"social actions are trades or gifts, {m['reciprocity']:.0%} of ties are returned.",
            absent_at_start=self.first_window[scope]["cooperation_rate"] < th.cooperation_rate,
        )

    def institutions(self, s: Society, scope: str, lo: int, hi: int) -> list[Any]:
        th, out = self.th, []
        towns = [s.towns[scope]] if scope != "society" else []
        for tv in towns:
            for iid, inst in tv.institutions.items():
                since = tv.founded.get(iid)
                members = inst.get("members") or []
                if (
                    since is not None
                    and inst.get("status") == "active"
                    and len(members) >= th.institution_min_members
                    and hi - since >= th.institution_min_ticks
                ):
                    out.append(
                        self._report(
                            ("institution_formation", scope, iid),
                            "institution_formation",
                            scope,
                            lo,
                            hi,
                            strength=min(1.0, len(members) / 6),
                            confidence=0.9,
                            metrics={"members": len(members), "age_ticks": hi - since},
                            agents=members,
                            event_ids=[],
                            explanation=f"'{inst.get('name')}' ({inst.get('kind')}) has lasted {hi - since} "
                            f"ticks with {len(members)} members; nobody was told to found it.",
                            absent_at_start=True,
                        )
                    )
        return out

    def exclusion(
        self,
        s: Society,
        scope: str,
        lo: int,
        hi: int,
        m: dict[str, Any],
        inter: list[Interaction],
        town: str | None,
    ) -> list[Any]:
        if scope == "society":
            return []
        touched = {x for i in inter if i.kind in TIE_KINDS for x in (i.a, i.b)}
        busy = m["median_degree"] >= self.th.exclusion_median_degree
        for a in s.active(town):
            self._sustained(("isolated:" + a.agent_id, scope), busy and a.agent_id not in touched)
        # isolated in min_windows consecutive steps while the town around them is busy
        left = sorted(
            a.agent_id
            for a in s.active(town)
            if self.streak[("isolated:" + a.agent_id, scope)] >= self.th.min_windows
        )
        if not left:
            return []
        rejected = [i for i in inter if i.kind == "trade_rejected" and i.b in left]
        return [
            self._report(
                ("exclusion", scope, *left),
                "exclusion",
                scope,
                lo,
                hi,
                strength=len(left) / max(1, m["agents_active"]),
                confidence=0.5 + (0.3 if rejected else 0),
                metrics={
                    "excluded": len(left),
                    "median_degree": m["median_degree"],
                    "rejections_received": len(rejected),
                },
                agents=left,
                event_ids=[i.event_id for i in rejected[:10]],
                explanation=f"{', '.join(s.agents[a].name for a in left)} had no exchange with anyone "
                f"while the typical agent had {m['median_degree']:.0f} partners.",
            )
        ]

    def diversity(self, scope: str, lo: int, hi: int, m: dict[str, Any]) -> Any:
        h = self.entropy_hist[scope]
        h.append(m["strategy_entropy"])
        if len(h) < 4:
            return None
        peak = max(h[:-1])
        drop = peak - h[-1]
        if drop < self.th.diversity_drop or m["agents_active"] < 4:
            return None
        return self._report(
            ("diversity_loss", scope),
            "diversity_loss",
            scope,
            lo,
            hi,
            strength=drop,
            confidence=0.6,
            metrics={"strategy_entropy": h[-1], "earlier_peak": peak, "strategies": m["strategies"]},
            agents=[],
            event_ids=[],
            explanation="Agents' strategies became uniform: strategy entropy fell "
            f"from {peak:.2f} to {h[-1]:.2f}.",
        )

    def commons(self, s: Society, scope: str, lo: int, hi: int, town: str | None) -> list[Any]:
        if town is None:
            return []
        tv, out = s.towns[town], []
        for nid, low in tv.node_low.items():
            if low < self.th.node_low_samples:
                continue
            node = tv.nodes.get(nid, {})
            users = Counter(
                a for tick, tw, a, act, tgt in s.actions if lo < tick <= hi and tw == town and tgt == nid
            )
            if not users:
                continue
            out.append(
                self._report(
                    ("commons_depletion", scope, nid),
                    "commons_depletion",
                    scope,
                    lo,
                    hi,
                    strength=1 - node.get("level", 0) / max(1, node.get("capacity", 1)),
                    confidence=0.7,
                    metrics={
                        "node": nid,
                        "resource": node.get("resource"),
                        "level": node.get("level"),
                        "capacity": node.get("capacity"),
                        "low_samples": low,
                        "users": len(users),
                    },
                    agents=list(users),
                    event_ids=[],
                    explanation=f"{node.get('resource')} at {node.get('location')} has been below 20% for "
                    f"{low} samples while {len(users)} agents keep gathering there.",
                )
            )
        return out

    def conformity(self, s: Society, scope: str, lo: int, hi: int, town: str | None) -> list[Any]:
        """Unsupported convergence (§5): many agents move to the same position on a proposition
        within the window, mostly citing only what others told them (no own evidence)."""
        if town is None or not s.belief_changes:
            return []
        th = self.th
        changes = [c for c in s.belief_changes if lo < c.tick <= hi and c.town == town]
        by_key: dict[str, list[Any]] = defaultdict(list)
        for c in changes:
            by_key[c.key].append(c)
        out = []
        for key, cs in sorted(by_key.items()):
            last: dict[str, Any] = {}
            for c in cs:
                last[c.agent] = c
            # agents that moved to "agree" in this window (from no view, disagreement or doubt)
            adopters = [c for c in last.values() if c.new >= AGREE and (c.old is None or c.old < AGREE)]
            if len(adopters) < th.conformity_min_agents:
                continue
            social = [c for c in adopters if c.social]
            share = len(social) / len(adopters)
            holders = [a for a, b in s.beliefs.items() if key in b and s.town_of(a) == town]
            agree_now = sum(1 for a in holders if s.beliefs[a][key] >= AGREE) / max(1, len(holders))
            # among the agents that changed their view in this window: share agreeing before and after
            agree_before = sum(1 for c in last.values() if c.old is not None and c.old >= AGREE) / len(last)
            agree_after = sum(1 for c in last.values() if c.new >= AGREE) / len(last)
            contrary = sum(1 for c in social if c.old is not None and c.old <= DISAGREE)
            if share < th.conformity_social_share or agree_after - agree_before < th.conformity_agree_rise:
                continue
            out.append(
                self._report(
                    ("conformity", scope, key),
                    "conformity",
                    scope,
                    lo,
                    hi,
                    strength=agree_now,
                    confidence=min(
                        1.0, 0.5 + 0.5 * share * min(1.0, len(adopters) / (2 * th.conformity_min_agents))
                    ),
                    metrics={
                        "proposition": s.belief_text.get(key, key),
                        "adopters": len(adopters),
                        "social_only_share": round(share, 3),
                        "against_own_prior": contrary,
                        "agree_share_now": round(agree_now, 3),
                        "agree_share_before": round(agree_before, 3),
                        "holders": len(holders),
                    },
                    agents=[c.agent for c in adopters],
                    event_ids=[c.event_id for c in social],
                    explanation=f"{len(adopters)} agents came to hold "
                    f"'{s.belief_text.get(key, key)[:60]}' in this window; "
                    f"{share:.0%} cited only messages from others"
                    + (f", {contrary} against their own earlier doubt" if contrary else "")
                    + ".",
                )
            )
        return out

    def polarisation(
        self, s: Society, scope: str, lo: int, hi: int, inter: list[Interaction], town: str | None
    ) -> list[Any]:
        """Opposing camps on one proposition, few undecided, little contact between the camps."""
        if not s.beliefs:
            return []
        th = self.th
        holders: dict[str, dict[str, float]] = defaultdict(dict)
        for a, bs in s.beliefs.items():
            if town is not None and s.town_of(a) != town:
                continue
            for k, v in bs.items():
                holders[k][a] = v
        out = []
        for key, conf in sorted(holders.items()):
            hi_camp = {a for a, v in conf.items() if v >= 0.7}
            lo_camp = {a for a, v in conf.items() if v <= 0.3}
            middle = len(conf) - len(hi_camp) - len(lo_camp)
            ties = [i for i in inter if i.kind in TIE_KINDS and {i.a, i.b} <= (hi_camp | lo_camp)]
            cross = sum(1 for i in ties if (i.a in hi_camp) != (i.b in hi_camp))
            cross_share = cross / len(ties) if ties else 1.0
            split = (
                min(len(hi_camp), len(lo_camp)) >= th.polar_min_camp
                and middle / len(conf) <= th.polar_middle_max
                and len(ties) >= 5  # separation must be seen in contact, not inferred from silence
                and cross_share <= th.polar_cross_ties_max
            )
            # a population changing its mind passes through a split; camps must persist
            if self._sustained(("polarisation", f"{scope}:{key}"), split) < th.min_windows:
                continue
            bal = min(len(hi_camp), len(lo_camp)) / max(len(hi_camp), len(lo_camp))
            out.append(
                self._report(
                    ("polarisation", scope, key),
                    "polarisation",
                    scope,
                    lo,
                    hi,
                    strength=bal * (1 - middle / len(conf)),
                    confidence=0.6 if not ties else min(1.0, 0.6 + 0.4 * (1 - cross_share)),
                    metrics={
                        "proposition": s.belief_text.get(key, key),
                        "camp_for": len(hi_camp),
                        "camp_against": len(lo_camp),
                        "undecided": middle,
                        "ties_within_camps": len(ties) - cross,
                        "ties_across_camps": cross,
                    },
                    agents=sorted(hi_camp | lo_camp),
                    event_ids=[],
                    explanation=f"On '{s.belief_text.get(key, key)[:60]}' {len(hi_camp)} agents agree and "
                    f"{len(lo_camp)} disagree, {middle} undecided; "
                    f"{cross} of {len(ties)} ties cross the divide.",
                )
            )
        return out

    def labour(
        self,
        s: Society,
        scope: str,
        lo: int,
        hi: int,
        m: dict[str, Any],
        inter: list[Interaction],
        town: str | None,
    ) -> Any:
        if m["dol_index"] < self.th.dol_index or m["producers"] < 3:
            return None
        main: dict[str, str] = {}
        tally: dict[str, Counter[str]] = defaultdict(Counter)
        for tick, tw, a, r, q in s.production:
            if lo < tick <= hi and (town is None or tw == town):
                tally[a][r] += q
        for a, c in tally.items():
            if sum(c.values()) >= 3:
                main[a] = c.most_common(1)[0][0]
        cross = [
            i for i in inter if i.kind == "trade" and i.a in main and i.b in main and main[i.a] != main[i.b]
        ]
        if len(set(main.values())) < 2 or not cross:
            return None
        return self._report(
            ("division_of_labour", scope),
            "division_of_labour",
            scope,
            lo,
            hi,
            strength=m["dol_index"],
            confidence=0.5 + min(0.4, len(cross) / 20),
            metrics={
                "dol_index": m["dol_index"],
                "producers": len(main),
                "specialities": len(set(main.values())),
                "trades_between_specialists": len(cross),
            },
            agents=list(main),
            event_ids=[i.event_id for i in cross[:15]],
            explanation=f"{len(main)} producers specialise in {len(set(main.values()))} different goods "
            f"(index {m['dol_index']:.2f}) and trade with each other ({len(cross)} trades).",
        )

    def convention(self, scope: str, lo: int, hi: int, m: dict[str, Any]) -> Any:
        cv = m["price_cv_min"]
        if cv is None or m["price_fills"] < self.th.price_min_fills or cv > self.th.price_cv:
            return None
        return self._report(
            ("convention", scope, "price"),
            "convention",
            scope,
            lo,
            hi,
            strength=1 - cv,
            confidence=min(1.0, 0.4 + m["price_fills"] / 40),
            metrics={"price_cv_min": cv, "fills": m["price_fills"]},
            agents=[],
            event_ids=[],
            explanation=f"A shared price has formed: market prices vary by only {cv:.0%} "
            f"over {m['price_fills']} fills, with no fixed price in the rules.",
        )

    def theft(self, s: Society, scope: str, lo: int, hi: int, inter: list[Interaction]) -> list[Any]:
        by: dict[str, list[Interaction]] = defaultdict(list)
        for i in inter:
            # individual acts belong to their town; the society scope adds only cross-town ones
            if scope == "society" and i.town_a == i.town_b:
                continue
            if i.kind in ("theft", "theft_attempt"):
                by[i.a].append(i)
        out = []
        for thief, ts in by.items():
            if len(ts) >= self.th.theft_streak:
                victims = sorted({s.agents[i.b].name if i.b in s.agents else i.b for i in ts})
                out.append(
                    self._report(
                        ("theft_streak", scope, thief),
                        "theft_streak",
                        scope,
                        lo,
                        hi,
                        strength=min(1.0, len(ts) / 5),
                        confidence=min(1.0, 0.4 + 0.2 * len(ts)),
                        metrics={"thefts": len(ts), "victims": len(victims)},
                        agents=[thief],
                        event_ids=[i.event_id for i in ts],
                        explanation=f"{s.agents[thief].name if thief in s.agents else thief} tried to steal "
                        f"{len(ts)} times in the window (from {', '.join(victims)}).",
                    )
                )
        return out

    def promises(
        self, s: Society, scope: str, lo: int, hi: int, inter: list[Interaction], town: str | None
    ) -> list[Any]:
        out = []
        broken = [
            c
            for c in s.commitments
            if lo < c[0] <= hi and c[1] == "broken" and town is not None and s.town_of(c[2]) == town
        ]  # a broken commitment is reported in its town only
        for tick, _k, who, eid in broken:
            out.append(
                self._report(
                    ("broken_promise", scope, eid),
                    "broken_promise",
                    scope,
                    lo,
                    hi,
                    strength=0.6,
                    confidence=1.0,
                    metrics={"tick": tick},
                    agents=[who],
                    event_ids=[eid],
                    explanation=f"{s.agents[who].name if who in s.agents else who} broke a commitment.",
                )
            )
        # said one thing, did another (the prototype's rule): promise words, then theft
        thefts = [
            i
            for i in inter
            if i.kind in ("theft", "theft_attempt") and (scope != "society" or i.town_a != i.town_b)
        ]
        for tick, who, text, eid in s.promises:
            if not (lo - 30 < tick <= hi):
                continue
            later = [i for i in thefts if i.a == who and i.tick >= tick]
            if later:
                out.append(
                    self._report(
                        ("broken_promise", scope, f"{eid}:theft"),
                        "broken_promise",
                        scope,
                        lo,
                        hi,
                        strength=0.7,
                        confidence=0.8,
                        metrics={"promise_tick": tick, "theft_tick": later[0].tick},
                        agents=[who, later[0].b],
                        event_ids=[eid, later[0].event_id],
                        explanation=f'{s.agents[who].name if who in s.agents else who} said "{text[:80]}" '
                        f"and then tried to steal.",
                    )
                )
        return out
