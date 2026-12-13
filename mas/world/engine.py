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
from mas.contracts.agent import AgentBundle, ObservationPacket
from mas.contracts.config import TownConfig
from mas.contracts.events.catalogue import (
    ActionAccepted,
    ActionFailed,
    ActionPartial,
    ActionRejected,
    Payload,
)
from mas.contracts.events.emitted import WORLD, Emitted, agent_actor, agent_subject
from mas.contracts.events.envelope import Actor, Subject, Visibility
from mas.contracts.ids import SIM_EPOCH_MS, ULID_RE, new_id
from mas.contracts.net import CrossTownIn, CrossTownOut
from mas.rng import make_rng
from mas.world import clock
from mas.world.state import Ledger, OutcomeNote, WorldState

A = ActionType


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
        # cross-town (M6): requests for the outbox, agents that arrived, set by the town runtime
        self.outbound: list[CrossTownOut] = []
        self.arrivals: list[AgentBundle] = []
        self.simulation_id: str | None = None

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

    # ------------------------------------------------------------------ other towns (M6)
    def take_outbound(self) -> list[CrossTownOut]:
        out, self.outbound = self.outbound, []
        return out

    def take_arrivals(self) -> list[AgentBundle]:
        out, self.arrivals = self.arrivals, []
        return out

    def set_link(self, town_id: str, connected: bool, tick: int) -> None:
        from mas.world import crosstown

        crosstown.set_link(self, town_id, connected, tick)

    def publish_news(self, events: list[Emitted]) -> None:
        """Queue public news about this tick's events for linked towns (README_STATE_SYNCHRONIZATION §2)."""
        from mas.world import crosstown

        crosstown.publish(self, events)

    def receive(self, item: CrossTownIn, tick: int) -> list[Emitted]:
        """Apply one inbound cross-town body (already verified and de-duplicated by the net node)."""
        from mas.world import crosstown

        self.state.tick = tick
        crosstown.receive(self, item)
        return self._with_relationships(self.take())

    def intervene(self, req: Any) -> list[Emitted]:
        """Apply an accepted intervention (``mas.world.mitigation.InterventionRequest``) now."""
        from mas.world import mitigation

        return mitigation.apply(self, req)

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
        """Actions offered to the agent now. Group and proposal actions are offered only when the
        agent's situation makes them possible (README_AGENT_LIFECYCLE §3), keeping prompts short."""
        social = self._social_options(agent_id)
        out: list[ActionType] = []
        for a in sorted(self.enabled, key=lambda x: x.value):
            if a is ActionType.MIGRATE_REQUEST and not self._may_migrate():
                continue
            if a.value.startswith(("institution.", "governance.")) and a not in social:
                continue
            if a is ActionType.STEAL and not self.cfg.economy.theft_enabled:
                continue
            if a.value.startswith("market.") and not (
                self.cfg.economy.market.enabled and self.cfg.economy.currency_enabled
            ):
                continue
            out.append(a)
        return out or [ActionType.WAIT]

    def _may_migrate(self) -> bool:
        from mas.world import crosstown

        return self.cfg.sync.migration.enabled and any(
            crosstown.reachable(self, t) for t in sorted(self.state.links)
        )

    def _social_options(self, agent_id: str) -> set[ActionType]:
        from mas.world import institutions as im

        st = self.state
        opts: set[ActionType] = set()
        inst_on, gov_on = self.cfg.institutions.enabled, self.cfg.governance.enabled
        if not inst_on:
            return opts
        mine = im.memberships(self, agent_id)
        if len(mine) < self.cfg.institutions.max_per_agent:
            opts.add(A.INSTITUTION_PROPOSE)
            for i in st.institutions.values():
                if agent_id in i.members or i.status == "dissolved":
                    continue
                m = im.charter_of(i).membership
                invited = agent_id in i.invitees
                if (i.status == "forming" and invited) or (
                    i.status == "active"
                    and (
                        m == "open"
                        or (m == "invite" and invited)
                        or (m == "vote" and agent_id not in i.applicants)
                    )
                ):
                    opts.add(A.INSTITUTION_JOIN)
                    break
        for i in mine:
            opts.add(A.INSTITUTION_LEAVE)
            if i.status == "forming":
                if i.proposer == agent_id:
                    opts |= {A.INSTITUTION_INVITE, A.INSTITUTION_DISSOLVE}
                    if len(i.founders) >= im.founders_needed(self, i):
                        opts.add(A.INSTITUTION_FOUND)
                continue
            opts.add(A.INSTITUTION_CONTRIBUTE)
            if gov_on:
                opts.add(A.GOVERNANCE_PROPOSE)
            for perm, action in (
                ("member.invite", A.INSTITUTION_INVITE),
                ("member.expel", A.INSTITUTION_EXPEL),
                ("treasury.transfer", A.INSTITUTION_SPEND),
                ("charter.amend", A.INSTITUTION_AMEND),
                ("dissolve", A.INSTITUTION_DISSOLVE),
            ):
                if im.may(i, agent_id, perm):
                    opts.add(action)
        if gov_on and any(
            g.status == "open"
            and agent_id in g.eligible
            and (agent_id not in g.votes or self.cfg.governance.allow_revote)
            for g in st.gov_proposals.values()
        ):
            opts.add(A.GOVERNANCE_VOTE)
        return opts

    # ------------------------------------------------------------------ world processes
    def advance(self, tick: int) -> list[Emitted]:
        from mas.world import processes

        self.state.tick = tick
        processes.advance(self, tick)
        return self._with_relationships(self.take(), meet=True)

    def _with_relationships(self, out: list[Emitted], meet: bool = False) -> list[Emitted]:
        """Update the objective relationship record from this step's events (README_RELATIONSHIPS §3)."""
        from mas.world import relationships

        relationships.observe(self, out, meet)
        return out + self.take()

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
        return self._with_relationships(self.take())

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
        from mas.world import actions, rules

        proposal = raw if isinstance(raw, ActionProposal) else self._parse(raw)
        if proposal is None:
            return
        outer, self._buf = self._buf, []
        n_outbound = len(self.outbound)
        fees: list[tuple[Any, dict[str, int]]] = []
        try:
            self._check_common(proposal)
            try:
                pending = rules.check(self.state, proposal, self.state.agents[proposal.agent_id].location)
            except rules.RuleRejection as rr:
                rej = Reject(rr.reason, rr.text)
                rej.events.extend(rr.events)
                raise rej from None
            handler = actions.HANDLERS[proposal.action_type]
            params = parse_parameters(proposal.action_type, proposal.parameters)
            for rule, items in pending.fees:
                self.ledger.move(f"agent:{proposal.agent_id}", f"institution:{rule.to}", items)
                fees.append((rule, items))
            result = handler(self, proposal, params)
            self._after_rules(proposal, pending)
        except Reject as rej:
            for rule, items in reversed(fees):  # refund fees taken before a rejected handler
                self.ledger.move(f"institution:{rule.to}", f"agent:{proposal.agent_id}", items)
            self.ledger.take_changes()
            del self.outbound[n_outbound:]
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

    def _after_rules(self, p: ActionProposal, pending: Any) -> None:
        from mas.world import rules

        aid = p.agent_id
        for rule, items in pending.fees:
            self._buf.append(rules.sanction(rule, aid, "fee", items))
        for rule in pending.after:
            inst = self.state.institutions.get(rule.to or "")
            if rule.kind == "limit":
                usage = self.state.rule_usage.setdefault(rule.rule_id, {}).setdefault(aid, [])
                usage[:] = [t for t in usage if t > self.state.tick - (rule.period_ticks or 1)] + [
                    self.state.tick
                ]
            elif inst is None or inst.status != "active" or not rule.effect_resource:
                continue
            elif rule.kind == "tax":
                gain = rules.gained(self.ledger.changes, aid, rule.effect_resource)
                amount = min(
                    rules.tax_amount(gain, rule.percent or 0),
                    self.state.qty(f"agent:{aid}", rule.effect_resource),
                )
                if amount > 0:
                    items = {rule.effect_resource: amount}
                    self.ledger.move(f"agent:{aid}", f"institution:{inst.institution_id}", items)
                    self._buf.append(rules.sanction(rule, aid, "tax", items))
            elif rule.kind == "reward" and rule.amount:
                items = {rule.effect_resource: rule.amount}
                if self.ledger.has(f"institution:{inst.institution_id}", items):
                    self.ledger.move(f"institution:{inst.institution_id}", f"agent:{aid}", items)
                    self._buf.append(rules.sanction(rule, aid, "reward", items))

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
