"""World Engine: the only writer of objective state (README_WORLD_ENGINE).

``WorldEngine.advance(tick)`` runs the deterministic world processes; ``resolve(proposals, tick)``
validates and applies agent proposals in a seeded order. Both return :class:`Emitted` records
that the town runtime turns into event envelopes and commits with the state, in one transaction.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from mas.contracts.actions import ActionProposal, ActionType, Change, RejectionReason, parse_parameters
from mas.contracts.agent import ObservationPacket
from mas.contracts.config import TownConfig
from mas.contracts.events.catalogue import (
    ActionAccepted,
    ActionFailed,
    ActionPartial,
    ActionRejected,
    Payload,
    ViolationAttempted,
)
from mas.contracts.events.envelope import Actor, Subject, Visibility
from mas.contracts.ids import ULID_RE, new_id
from mas.rng import make_rng
from mas.world import clock
from mas.world.state import Ledger, OutcomeNote, WorldState

# Simulated wall clock used only inside deterministic IDs: 2026-01-01T00:00:00Z + 1 s per tick.
SIM_EPOCH_MS = 1_767_225_600_000
WORLD = Actor(kind="world")

# Actions whose world-side mechanics belong to later milestones.
LATER_MILESTONE = {
    **{a: "institutions arrive in M4" for a in ActionType if a.value.startswith("institution.")},
    **{a: "governance arrives in M4" for a in ActionType if a.value.startswith("governance.")},
}


@dataclass(frozen=True)
class Emitted:
    """An event produced by the engine, before it gets a sequence number and an ID."""

    event_type: str
    payload: Payload
    actor: Actor = WORLD
    subject: Subject | None = None
    visibility: Visibility = "town"
    correlation_id: str | None = None


class Reject(Exception):
    def __init__(self, reason: RejectionReason, explanation: str) -> None:
        super().__init__(explanation)
        self.reason = reason
        self.explanation = explanation[:200]
        self.events: list[Emitted] = []  # emitted after the rejection (e.g. a rule violation)


@dataclass
class Result:
    """What an action handler returns when it succeeds."""

    partial: dict[str, Any] | None = None  # {"requested": ..., "applied": ...} for partial results
    extra_changes: list[Change] = field(default_factory=list)


def agent_subject(agent_id: str) -> Subject:
    return Subject(kind="agent", id=agent_id)


def agent_actor(agent_id: str) -> Actor:
    return Actor(kind="agent", id=agent_id)


class WorldEngine:
    def __init__(self, cfg: TownConfig, state: WorldState, seed: int) -> None:
        self.cfg = cfg
        self.state = state
        self.seed = seed
        self.town_id = cfg.town.town_id
        self.ledger = Ledger(state)
        self.resources = {r.id: r for r in cfg.resources}
        self.recipes = {r.id: r for r in cfg.recipes}
        self.locations = {loc.id: loc for loc in cfg.world_template.locations}
        self.markets = sorted(loc.id for loc in cfg.world_template.locations if loc.kind == "market")
        self.enabled = cfg.world_engine.enabled_actions()
        self.dist = _all_pairs(cfg)
        self._buf: list[Emitted] = []
        self._tick_start_nodes: dict[str, int] = {}

    # ------------------------------------------------------------------ utilities
    def new_id(self, prefix: str) -> str:
        """Deterministic prefixed ULID: depends only on seed, town and a counter in the state."""
        self.state.id_counter += 1
        rng = make_rng(self.seed, self.town_id, "id", self.state.id_counter)
        return new_id(prefix, rng, SIM_EPOCH_MS + self.state.tick * 1000)

    def rng(self, *purpose: str | int) -> Any:
        return make_rng(self.seed, self.town_id, *purpose, self.state.tick)

    def emit(
        self,
        event_type: str,
        payload: Payload,
        *,
        actor: Actor = WORLD,
        subject: Subject | None = None,
        visibility: Visibility = "town",
        correlation_id: str | None = None,
    ) -> None:
        self._buf.append(Emitted(event_type, payload, actor, subject, visibility, correlation_id))

    def take(self) -> list[Emitted]:
        out, self._buf = self._buf, []
        return out

    @property
    def tpd(self) -> int:
        return self.cfg.simulation.ticks_per_day

    def season(self, tick: int | None = None) -> clock.Season:
        t = self.state.tick if tick is None else tick
        return clock.season(t, self.tpd, self.cfg.simulation.days_per_season)

    def time_of_day(self) -> clock.TimeOfDay:
        return clock.time_of_day(self.state.tick, self.tpd)

    def shock_multiplier(self, key: str) -> float:
        m = 1.0
        for s in self.state.shocks:
            m *= s.effect.get(key, 1.0)
        return m

    def travel_ticks(self, src: str, dst: str) -> int | None:
        d = self.dist.get(src, {}).get(dst)
        if d is None:
            return None
        factor = {"rain": 1.2, "storm": 1.5, "cold": 1.1}.get(self.state.weather, 1.0)
        if self.time_of_day() == "night":
            factor *= self.cfg.world.night_travel_factor
        factor *= self.shock_multiplier("travel")
        return max(1, math.ceil(d * factor))

    def co_located(self, a: str, b: str) -> bool:
        sa, sb = self.state.agents.get(a), self.state.agents.get(b)
        if sa is None or sb is None:
            return False
        travelling = (sa.activity and sa.activity.kind == "travel") or (
            sb.activity and sb.activity.kind == "travel"
        )
        return sa.location == sb.location and not travelling

    def note_outcome(self, agent_id: str, proposal_id: str, result: str, reason: str | None = None) -> None:
        agent = self.state.agents.get(agent_id)
        if agent is None:
            return
        agent.outcomes.append(OutcomeNote(proposal_id=proposal_id, result=result, reason=reason))
        del agent.outcomes[: -self.cfg.lifecycle.observation.max_items]

    def permitted_actions(self, agent_id: str) -> list[ActionType]:
        out: list[ActionType] = []
        for a in sorted(self.enabled, key=lambda x: x.value):
            if a in LATER_MILESTONE or a is ActionType.MIGRATE_REQUEST:
                continue
            if a is ActionType.STEAL and not self.cfg.economy.theft_enabled:
                continue
            if a.value.startswith("market.") and not (
                self.cfg.economy.market.enabled and self.cfg.economy.currency_enabled
            ):
                continue
            out.append(a)
        return out or [ActionType.WAIT]

    # ------------------------------------------------------------------ world processes
    def advance(self, tick: int) -> list[Emitted]:
        from mas.world import processes

        self.state.tick = tick
        processes.advance(self, tick)
        return self.take()

    # ------------------------------------------------------------------ perception
    def observe(self, agent_id: str) -> ObservationPacket:
        from mas.world import perception

        return perception.observe(self, agent_id)

    def consume_observation(self, agent_id: str, packet: ObservationPacket) -> list[Emitted]:
        from mas.world import perception

        perception.consume(self, agent_id, packet)
        return self.take()

    # ------------------------------------------------------------------ resolution
    def resolve(self, proposals: Sequence[ActionProposal | dict[str, Any]], tick: int) -> list[Emitted]:
        """Resolve one tick's proposals in a seeded random order (README_WORLD_ENGINE §2)."""
        self.state.tick = tick
        self._tick_start_nodes = {
            nid: self.state.qty(f"node:{nid}", n.resource) for nid, n in self.state.nodes.items()
        }
        order = make_rng(self.seed, self.town_id, "resolution", tick).permutation(len(proposals))
        for index, i in enumerate(order.tolist()):
            self._resolve_one(proposals[i], index)
        return self.take()

    def node_level_at_tick_start(self, node_id: str) -> int:
        return self._tick_start_nodes.get(node_id, 0)

    def _parse(self, raw: dict[str, Any]) -> ActionProposal | None:
        try:
            return ActionProposal.model_validate(raw)
        except ValidationError:
            pid = raw.get("proposal_id")
            agent_id = raw.get("agent_id")
            if not isinstance(pid, str) or not re.fullmatch(rf"prop-{ULID_RE}", pid):
                pid = self.new_id("prop")
            raw_type = raw.get("action_type")
            atype: ActionType | None = None
            if isinstance(raw_type, str) and raw_type in {a.value for a in ActionType}:
                atype = ActionType(raw_type)
            reason = RejectionReason.UNKNOWN_ACTION if atype is None else RejectionReason.INVALID_PARAMETERS
            self.emit(
                "world.action_rejected",
                ActionRejected(proposal_id=pid, action_type=atype, reason=reason, explanation=reason.value),
                actor=agent_actor(agent_id)
                if isinstance(agent_id, str) and agent_id in self.state.agents
                else WORLD,
                subject=agent_subject(agent_id)
                if isinstance(agent_id, str) and agent_id in self.state.agents
                else None,
                visibility="private",
            )
            if isinstance(agent_id, str):
                self.note_outcome(agent_id, pid, "rejected", reason.value)
            return None

    def _resolve_one(self, raw: ActionProposal | dict[str, Any], index: int) -> None:
        from mas.world import actions

        proposal = raw if isinstance(raw, ActionProposal) else self._parse(raw)
        if proposal is None:
            return
        outer, self._buf = self._buf, []
        try:
            self._check_common(proposal)
            handler = actions.HANDLERS[proposal.action_type]
            params = parse_parameters(proposal.action_type, proposal.parameters)
            result = handler(self, proposal, params)
        except Reject as rej:
            self.ledger.take_changes()
            self._buf = outer
            self.emit(
                "world.action_rejected",
                ActionRejected(
                    proposal_id=proposal.proposal_id,
                    action_type=proposal.action_type,
                    reason=rej.reason,
                    explanation=rej.explanation
                    if self.cfg.world_engine.rejection_feedback == "reason_and_text"
                    else None,
                    resolution_index=index,
                ),
                actor=agent_actor(proposal.agent_id),
                subject=agent_subject(proposal.agent_id),
                visibility="private",
            )
            self._buf.extend(rej.events)
            self.note_outcome(proposal.agent_id, proposal.proposal_id, "rejected", rej.reason.value)
            return
        domain, self._buf = self._buf, outer
        changes = self.ledger.take_changes() + result.extra_changes
        if result.partial is not None:
            self.emit(
                "world.action_partial",
                ActionPartial(
                    proposal_id=proposal.proposal_id,
                    action_type=proposal.action_type,
                    requested=result.partial["requested"],
                    applied=result.partial["applied"],
                    changes=changes,
                    resolution_index=index,
                ),
                actor=agent_actor(proposal.agent_id),
                subject=agent_subject(proposal.agent_id),
            )
            self.note_outcome(proposal.agent_id, proposal.proposal_id, "partial")
        else:
            self.emit(
                "world.action_accepted",
                ActionAccepted(
                    proposal_id=proposal.proposal_id,
                    action_type=proposal.action_type,
                    changes=changes,
                    resolution_index=index,
                ),
                actor=agent_actor(proposal.agent_id),
                subject=agent_subject(proposal.agent_id),
            )
            self.note_outcome(proposal.agent_id, proposal.proposal_id, "accepted")
        self._buf.extend(domain)

    def _check_common(self, p: ActionProposal) -> None:
        agent = self.state.agents.get(p.agent_id)
        if agent is None:
            raise Reject(RejectionReason.ACTOR_UNAVAILABLE, "unknown agent")
        if agent.identity.status != "active":
            raise Reject(RejectionReason.ACTOR_UNAVAILABLE, f"agent is {agent.identity.status}")
        if agent.activity is not None:
            raise Reject(RejectionReason.ACTOR_UNAVAILABLE, f"agent is busy ({agent.activity.kind})")
        if p.action_type not in self.enabled:
            raise Reject(RejectionReason.NOT_PERMITTED, "action not enabled in this run")
        if p.action_type in LATER_MILESTONE:
            raise Reject(RejectionReason.NOT_PERMITTED, LATER_MILESTONE[p.action_type])
        resource = p.parameters.get("resource")
        for rule in self.state.rules:
            if rule.kind != "forbid":
                continue
            if rule.action_type not in (None, p.action_type.value):
                continue
            if rule.location not in (None, agent.location):
                continue
            if rule.resource not in (None, resource):
                continue
            rej = Reject(RejectionReason.FORBIDDEN_BY_RULE, rule.text or "forbidden by a rule")
            rej.events.append(
                Emitted(
                    "governance.violation_attempted",
                    ViolationAttempted(rule_id=rule.rule_id, agent_id=p.agent_id, action_type=p.action_type),
                    agent_actor(p.agent_id),
                    agent_subject(p.agent_id),
                )
            )
            raise rej

    # ------------------------------------------------------------------ interruption
    def fail_activity(self, agent_id: str, cause: str) -> None:
        """Interrupt an activity (e.g. agent incapacitated): refund unconsumed inputs (§5)."""
        agent = self.state.agents[agent_id]
        act = agent.activity
        if act is None:
            return
        refund = act.data.get("inputs") or {}
        if refund:
            self.ledger.create(f"agent:{agent_id}", refund, "refund")
            self.ledger.take_changes()
        agent.activity = None
        if act.kind in ("craft", "build", "travel"):
            atype = {"craft": ActionType.CRAFT, "build": ActionType.BUILD, "travel": ActionType.MOVE}[
                act.kind
            ]
            self.emit(
                "world.action_failed",
                ActionFailed(proposal_id=act.proposal_id, action_type=atype, cause=cause),
                actor=agent_actor(agent_id),
                subject=agent_subject(agent_id),
            )
            self.note_outcome(agent_id, act.proposal_id, "failed")


def _all_pairs(cfg: TownConfig) -> dict[str, dict[str, int]]:
    """Shortest travel time between every pair of locations (Floyd-Warshall; maps are small)."""
    ids = sorted(loc.id for loc in cfg.world_template.locations)
    inf = math.inf
    d: dict[str, dict[str, float]] = {a: {b: (0 if a == b else inf) for b in ids} for a in ids}
    for a, b, w in cfg.world_template.edges:
        d[a][b] = min(d[a][b], w)
        d[b][a] = min(d[b][a], w)
    for k in ids:
        for i in ids:
            dik = d[i][k]
            if dik == inf:
                continue
            for j in ids:
                if dik + d[k][j] < d[i][j]:
                    d[i][j] = dik + d[k][j]
    return {a: {b: int(v) for b, v in row.items() if v != inf} for a, row in d.items()}
