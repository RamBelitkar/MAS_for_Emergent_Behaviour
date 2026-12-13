"""Interaction rate for the town screen (README_TOWN_DASHBOARD §3.1).

An **interaction** is one resident directing an action at another resident (descriptive count,
not an observer metric):

=========  ============================================================  ===============
kind       event                                                         counted as
=========  ============================================================  ===============
message    ``communication.message_sent`` on direct, local, group or      one per recipient
           cross-town direct channels (board posts address nobody, so
           they are not counted)
trade      ``trade.committed``                                           one per pair
gift       ``economy.transfer_made`` with kind ``gift`` agent → agent     one
promise    ``commitment.made``                                           one
theft      ``economy.theft_attempted``                                   one
=========  ============================================================  ===============

Counts are bucketed in windows of half a day. The **rate** is interactions per active resident
per day, so a town with more people is not "more interactive" just because it is bigger. The
**smoothed rate** averages the rate over the last four windows (two days); it is the line on the
town screen, because a single half-day holds few interactions and jumps around. Both
residents of an interaction count it in their own totals. The tracker is filled once from the
stored log, then kept current from each commit, so the API never rescans the log.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from mas.contracts.api import InteractionPoint, InteractionSeries, ResidentInteractions
from mas.contracts.events import EventEnvelope
from mas.town.runtime import TownRuntime

KINDS = ("message", "trade", "gift", "promise", "theft")
TYPES = [
    "communication.message_sent",
    "trade.committed",
    "economy.transfer_made",
    "commitment.made",
    "economy.theft_attempted",
]
PAIR_CHANNELS = {"direct", "local", "group", "cross_town_direct"}
MAX_POINTS = 400
ROLLING = (
    4  # windows in the smoothed rate (two days)  # windows kept for the chart (200 days at two windows a day)
)


@dataclass
class Bucket:
    kinds: Counter[str] = field(default_factory=Counter)
    cross_town: int = 0
    active: int = 0


def pairs(env: EventEnvelope) -> list[tuple[str, str, str, bool]]:
    """(kind, a, b, cross_town) for each interaction in one event; ``b`` may live in another town."""
    p = env.payload
    t = env.event_type
    actor = env.actor.id if env.actor is not None else None
    if t == "communication.message_sent":
        channel = p.get("channel")
        if channel not in PAIR_CHANNELS or actor is None:
            return []
        cross = channel == "cross_town_direct"
        return [("message", actor, r, cross) for r in p.get("recipients") or [] if r != actor]
    if t == "trade.committed":
        ids = sorted({x["from_id"] for x in p["transfers"]} | {x["to_id"] for x in p["transfers"]})
        ids = [i for i in ids if i.startswith("agent-")]
        cross = bool(p.get("cross_town"))
        return [("trade", ids[i], ids[j], cross) for i in range(len(ids)) for j in range(i + 1, len(ids))]
    if t == "economy.transfer_made":
        if p.get("kind") == "gift" and p.get("from_kind") == "agent" and p.get("to_kind") == "agent":
            return [("gift", p["from_id"], p["to_id"], False)]
        return []
    if t == "commitment.made":
        return [("promise", p["from_agent"], p["to_agent"], False)]
    if t == "economy.theft_attempted":
        return [("theft", p["thief_id"], p["victim_id"], False)]
    return []


class InteractionTracker:
    def __init__(self, rt: TownRuntime) -> None:
        self.rt = rt
        self.window = max(1, rt.cfg.simulation.ticks_per_day // 2)
        self.buckets: dict[int, Bucket] = defaultdict(Bucket)
        self.totals: Counter[str] = Counter()
        self.recent: dict[int, Counter[str]] = defaultdict(Counter)  # window -> agent -> count
        self.partners: dict[str, set[str]] = defaultdict(set)
        self._add(rt.store.events(types=TYPES))
        rt.on_commit.append(lambda envs, _tick: self._commit(envs))

    def _commit(self, envs: list[EventEnvelope]) -> None:
        self._add(e for e in envs if e.event_type in TYPES)
        self.buckets[self.rt.tick // self.window].active = self._active()

    def _active(self) -> int:
        return sum(1 for a in self.rt.engine.state.agents.values() if a.identity.status == "active")

    def _add(self, envs: Iterable[EventEnvelope]) -> None:
        for env in envs:
            w = env.simulation_tick // self.window
            b = self.buckets[w]
            for kind, a, other, cross in pairs(env):
                b.kinds[kind] += 1
                b.cross_town += cross
                for x, y in ((a, other), (other, a)):
                    self.totals[x] += 1
                    self.recent[w][x] += 1
                    self.partners[x].add(y)
        for w in [w for w in self.recent if w < self.rt.tick // self.window - 2]:
            del self.recent[w]  # only the last full window is shown per resident

    def series(self) -> InteractionSeries:
        rt = self.rt
        current = rt.tick // self.window
        per_day = rt.cfg.simulation.ticks_per_day / self.window
        active_now = self._active()
        points = []
        first = max(0, current - MAX_POINTS)
        rates: list[float] = []
        for w in range(max(0, first - ROLLING + 1), current):  # completed windows only
            b = self.buckets.get(w, Bucket())
            n = sum(b.kinds.values())
            active = b.active or active_now
            rate = n / active * per_day if active else 0.0
            rates.append(rate)
            if w < first:
                continue
            recent = rates[-ROLLING:]
            points.append(
                InteractionPoint(
                    tick=w * self.window,
                    interactions=n,
                    per_resident_per_day=round(rate, 3),
                    rolling_per_resident_per_day=round(sum(recent) / len(recent), 3),
                    by_kind={k: b.kinds.get(k, 0) for k in KINDS},
                    cross_town=b.cross_town,
                    active_residents=active,
                )
            )
        last = self.recent.get(current - 1, Counter())
        st = rt.engine.state
        residents = [
            ResidentInteractions(
                agent_id=aid,
                name=a.identity.display_name,
                last_window=last.get(aid, 0),
                total=self.totals.get(aid, 0),
                partners=len(self.partners.get(aid, ())),
                status=a.identity.status,
            )
            for aid, a in sorted(st.agents.items())
            if a.identity.status != "removed"
        ]
        residents.sort(key=lambda r: (-r.last_window, -r.total, r.agent_id))
        return InteractionSeries(window_ticks=self.window, tick=rt.tick, points=points, residents=residents)
