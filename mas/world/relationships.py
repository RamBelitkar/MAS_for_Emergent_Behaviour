"""Objective relationship record (README_RELATIONSHIPS §2-§5).

Counters are written only here, by the engine, from the events of each step, so every counter
can be recomputed from the event log (``recompute``). Records are directed: ``relations[a][b]``
is a's history with b. A pair becomes acquainted when they first share a location, exchange
messages or trades, or belong to the same group (``relationship.acquainted``).
``relationship.updated`` is emitted for the derived reliability score (promises kept or broken)
and for harm (a detected theft); plain interaction counts produce no extra events.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any, Literal

from mas.contracts.events.catalogue import Acquainted, RelationshipUpdated
from mas.contracts.events.emitted import Emitted, agent_subject
from mas.world.state import RelationRecord, WorldState

How = Literal["co_located", "introduced", "group", "message", "trade"]

COUNTERS = tuple(
    f for f in RelationRecord.model_fields if f not in ("first_met_tick", "last_interaction_tick")
)


def reliability(r: RelationRecord) -> float:
    return round(
        (r.promises_kept_by_other + 1) / (r.promises_kept_by_other + r.promises_broken_by_other + 2), 6
    )


def familiarity(r: RelationRecord, tau: float) -> float:
    return round(1 - math.exp(-r.interactions / tau), 6)


def reciprocity(r: RelationRecord) -> float:
    given, received = r.gifts_given, r.gifts_received
    return round(min(given, received) / max(given, received), 6) if max(given, received) else 0.0


class Recorder:
    """Applies counter updates to a state; collects acquaintance and update events."""

    def __init__(self, state: WorldState) -> None:
        self.state = state
        self.events: list[Emitted] = []

    def record(self, a: str, b: str, how: How) -> RelationRecord | None:
        if a == b or a not in self.state.agents or b not in self.state.agents:
            return None
        row = self.state.relations.setdefault(a, {})
        rec = row.get(b)
        if rec is None:
            tick = self.state.tick
            rec = row[b] = RelationRecord(first_met_tick=tick, last_interaction_tick=tick)
            self.events.append(
                Emitted(
                    "relationship.acquainted",
                    Acquainted(agent_id=a, other_id=b, how=how),
                    subject=agent_subject(a),
                )
            )
        return rec

    def bump(
        self, a: str, b: str, how: How, counts: dict[str, int] | None = None, interaction: bool = True
    ) -> RelationRecord | None:
        rec = self.record(a, b, how)
        if rec is None:
            return None
        for name, n in (counts or {}).items():
            setattr(rec, name, getattr(rec, name) + n)
        if interaction:
            rec.interactions += 1
            rec.last_interaction_tick = self.state.tick
        return rec

    def updated(self, a: str, b: str, dimension: str, old: float, new: float) -> None:
        if old != new:
            self.events.append(
                Emitted(
                    "relationship.updated",
                    RelationshipUpdated(agent_id=a, other_id=b, dimension=dimension, old=old, new=new),
                    subject=agent_subject(a),
                    visibility="private",
                )
            )

    def promise(self, to: str, frm: str, kept: bool) -> None:
        before = self.record(to, frm, "message")
        old = reliability(before) if before else 0.5
        rec = self.bump(
            to, frm, "message", {"promises_kept_by_other" if kept else "promises_broken_by_other": 1}
        )
        if rec is not None:
            self.updated(to, frm, "reliability", old, reliability(rec))

    def pair(self, a: str, b: str, how: How, both: dict[str, int]) -> None:
        self.bump(a, b, how, both)
        self.bump(b, a, how, both)

    def group(self, members: Iterable[str]) -> None:
        ms = sorted(members)
        for a in ms:
            for b in ms:
                if a != b:
                    self.record(a, b, "group")

    # ------------------------------------------------------------------ events
    def apply(self, em: Emitted) -> None:
        t, pl = em.event_type, em.payload
        actor = em.actor.id if em.actor.kind == "agent" else None
        subj = em.subject.id if em.subject is not None and em.subject.kind == "agent" else None
        if t == "communication.message_sent" and actor:
            for r in getattr(pl, "recipients", []):
                self.bump(actor, r, "message", {"messages_sent": 1})
                self.bump(r, actor, "message", {"messages_received": 1})
        elif t == "trade.committed":
            ids = sorted({x for tr in getattr(pl, "transfers", []) for x in (tr.from_id, tr.to_id)})
            if len(ids) == 2:
                self.pair(ids[0], ids[1], "trade", {"trades_completed": 1})
        elif t == "trade.proposal_rejected" and actor and subj:
            self.bump(subj, actor, "trade", {"trades_rejected": 1})  # subj proposed, actor declined
            self.bump(actor, subj, "trade")
        elif t == "economy.transfer_made" and getattr(pl, "kind", None) == "gift":
            frm, to = pl.from_id, pl.to_id  # type: ignore[attr-defined]
            self.bump(frm, to, "trade", {"gifts_given": 1})
            self.bump(to, frm, "trade", {"gifts_received": 1})
        elif t in ("commitment.fulfilled", "commitment.broken") and actor and em.subject is not None:
            self.promise(em.subject.id, actor, kept=t == "commitment.fulfilled")
        elif t == "economy.theft_detected":
            victim, thief = pl.victim_id, pl.thief_id  # type: ignore[attr-defined]
            before = self.record(victim, thief, "co_located")
            old = float(before.harm_received) if before else 0.0
            rec = self.bump(victim, thief, "co_located", {"harm_received": 1})
            if rec is not None:
                self.updated(victim, thief, "harm_received", old, float(rec.harm_received))
        elif t in ("institution.founded", "institution.member_joined"):
            inst = self.state.institutions.get(pl.institution_id)  # type: ignore[attr-defined]
            if inst is not None:
                self.group(inst.members)
        elif t == "governance.proposal_decided":
            gp = self.state.gov_proposals.get(pl.proposal_id)  # type: ignore[attr-defined]
            if gp is not None and gp.ballot == "open":
                voters = sorted(v for v, c in gp.votes.items() if c in ("yes", "no"))
                for a in voters:
                    for b in voters:
                        if a != b:
                            same = gp.votes[a] == gp.votes[b]
                            self.bump(
                                a,
                                b,
                                "group",
                                interaction=False,
                                counts={"votes_aligned" if same else "votes_opposed": 1},
                            )


def co_location(rec: Recorder, engine: Any) -> None:
    """Agents at the same place (not travelling) become acquainted."""
    ids = sorted(a for a, s in rec.state.agents.items() if s.identity.status != "removed")
    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            known = b in rec.state.relations.get(a, {})
            if not known and engine.co_located(a, b):
                rec.record(a, b, "co_located")
                rec.record(b, a, "co_located")


def observe(engine: Any, events: list[Emitted], meet: bool = False) -> None:
    """Called by the engine after each resolve/advance step with that step's events; ``meet``
    (once per tick, in the world process step) also acquaints co-located agents."""
    rec = Recorder(engine.state)
    for em in events:
        rec.apply(em)
    if meet:
        co_location(rec, engine)
    engine._buf.extend(rec.events)


def recompute(state_template: WorldState, events: list[Emitted]) -> dict[str, dict[str, dict[str, int]]]:
    """Counters rebuilt from events alone (acceptance test: counters derive from the log).

    ``state_template`` supplies agents, groups and proposals; ticks are not compared.
    """
    shadow = state_template.model_copy(deep=True)
    shadow.relations = {}
    rec = Recorder(shadow)
    for em in events:
        rec.apply(em)
    return {
        a: {b: {c: getattr(r, c) for c in COUNTERS} for b, r in row.items()}
        for a, row in shadow.relations.items()
    }
