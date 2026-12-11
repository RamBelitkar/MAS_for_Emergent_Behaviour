"""Collective decisions: proposals, votes, offices and rules (README_GOVERNANCE).

Every proposal belongs to one active institution (scope ``town`` means the town-scope
institution, if residents founded one). Eligible voters are fixed when the proposal opens.
The voting method is the institution's charter ``decision_rule``; the proposer sets quorum,
voting period (at least ``governance.min_voting_ticks``) and ballot. Proposals are decided by
the world process at the closing tick, or earlier once every eligible voter has voted.
A passed proposal's ``effect`` is applied by the engine; nothing is applied from free text.
"""

from __future__ import annotations

from mas.contracts.actions import (
    ActionProposal,
    Charter,
    GovernanceEffect,
    GovernanceProposeParams,
    GovernanceScope,
    GovernanceVoteParams,
    RejectionReason,
    RuleSpec,
    VotingSpec,
)
from mas.contracts.events.catalogue import (
    GovProposalCreated,
    InstitutionAmended,
    OfficeEvent,
    ProposalDecided,
    RuleEvent,
    VoteCast,
)
from mas.contracts.events.emitted import Emitted, agent_actor
from mas.world import institutions as inst_mod
from mas.world import voting
from mas.world.engine import Reject, Result, WorldEngine
from mas.world.institutions import subject
from mas.world.state import GovProposalState, InstitutionState, OfficeHolder, WorldRule

R = RejectionReason


def _require_enabled(e: WorldEngine) -> None:
    if not e.cfg.governance.enabled:
        raise Reject(R.NOT_PERMITTED, "proposals and votes are disabled in this run")


def resolve_scope(e: WorldEngine, scope: GovernanceScope) -> InstitutionState:
    if scope.kind == "town":
        inst = inst_mod.town_institution(e)
        if inst is None:
            raise Reject(R.TARGET_UNAVAILABLE, "there is no town-wide group")
        return inst
    inst = e.state.institutions.get(scope.id)
    if inst is None or inst.status == "dissolved":
        raise Reject(R.TARGET_UNAVAILABLE, "no such group")
    if inst.status != "active":
        raise Reject(R.NOT_PERMITTED, "the group has not been founded yet")
    return inst


def eligible_voters(inst: InstitutionState, method: str) -> list[str]:
    if method == "founder":
        return sorted(inst_mod.current_founders(inst))
    if method == "office_holder":
        return sorted(inst_mod.office_holders(inst))
    return sorted(inst.members)


def _office_ids(inst: InstitutionState) -> set[str]:
    return {o.office_id for o in inst_mod.charter_of(inst).offices}


def validate_rule(e: WorldEngine, inst: InstitutionState, spec: RuleSpec) -> None:
    eff, where = spec.effect, spec.applies_to
    if eff.kind not in e.cfg.governance.allowed_effect_kinds:
        raise Reject(R.NOT_PERMITTED, f"rules of kind {eff.kind} are not allowed in this run")
    if where.location is not None and where.location not in e.locations:
        raise Reject(R.INVALID_PARAMETERS, f"unknown location {where.location}")
    for res in (where.resource, eff.resource):
        if res is not None and res not in e.resources:
            raise Reject(R.INVALID_PARAMETERS, f"unknown resource {res}")
    if eff.to is not None:
        target = e.state.institutions.get(eff.to)
        if target is None or target.status != "active":
            raise Reject(R.INVALID_PARAMETERS, "the group named in 'to' does not exist")
    if eff.kind == "fee" and (eff.resource is None or not eff.amount):
        raise Reject(R.INVALID_PARAMETERS, "a fee needs resource and amount")
    if eff.kind == "tax" and (eff.resource is None or not eff.percent):
        raise Reject(R.INVALID_PARAMETERS, "a tax needs resource and percent")
    if eff.kind == "reward" and (eff.resource is None or not eff.amount):
        raise Reject(R.INVALID_PARAMETERS, "a reward needs resource and amount")
    if eff.kind == "limit" and (not eff.amount or not eff.period_ticks):
        raise Reject(R.INVALID_PARAMETERS, "a limit needs amount (actions) and period_ticks")
    if eff.kind == "require" and eff.requirement not in (None, "membership"):
        raise Reject(R.INVALID_PARAMETERS, "the only requirement is 'membership'")


def validate_effect(e: WorldEngine, inst: InstitutionState, kind: str, eff: GovernanceEffect) -> None:
    def need(ok: object, what: str) -> None:
        if not ok:
            raise Reject(R.INVALID_PARAMETERS, f"a {kind} proposal needs {what}")

    if kind == "rule":
        need(eff.rule, "effect.rule")
        assert eff.rule is not None
        validate_rule(e, inst, eff.rule)
    elif kind == "repeal_rule":
        need(eff.repeal_rule_id, "effect.repeal_rule_id")
        if not any(
            r.rule_id == eff.repeal_rule_id
            and r.scope_id == inst.institution_id
            and r.active_until_tick is None
            for r in e.state.rules
        ):
            raise Reject(R.TARGET_UNAVAILABLE, "no such rule of this group")
    elif kind == "amend_charter":
        need(eff.charter, "effect.charter")
        assert eff.charter is not None
        inst_mod.validate_charter(e, eff.charter)
    elif kind == "assign_office":
        need(eff.office_id and eff.candidate_id, "effect.office_id and effect.candidate_id")
        if eff.office_id not in _office_ids(inst):
            raise Reject(R.INVALID_PARAMETERS, f"the charter has no office {eff.office_id}")
        if eff.candidate_id not in inst.members:
            raise Reject(R.TARGET_UNAVAILABLE, "the candidate is not a member")
    elif kind == "remove_office_holder":
        need(eff.office_id, "effect.office_id")
        if eff.office_id not in inst.offices:
            raise Reject(R.TARGET_UNAVAILABLE, "nobody holds that office")
    elif kind == "spend":
        need(eff.spend and eff.spend_to, "effect.spend and effect.spend_to")
        assert eff.spend is not None
        unknown = sorted(set(eff.spend) - set(e.resources))
        if unknown:
            raise Reject(R.INVALID_PARAMETERS, f"unknown resource {unknown[0]}")
    elif kind == "admit_member":
        need(eff.member_id, "effect.member_id")
        assert eff.member_id is not None
        if eff.member_id not in e.state.agents or eff.member_id in inst.members:
            raise Reject(R.TARGET_UNAVAILABLE, "that person cannot be admitted")
    elif kind == "expel_member":
        need(eff.member_id, "effect.member_id")
        if eff.member_id not in inst.members:
            raise Reject(R.TARGET_UNAVAILABLE, "not a member")


# ---------------------------------------------------------------- action handlers
def do_propose(e: WorldEngine, p: ActionProposal, params: GovernanceProposeParams) -> Result:
    _require_enabled(e)
    inst = resolve_scope(e, params.scope)
    if p.agent_id not in inst.members:
        raise Reject(R.NOT_PERMITTED, "only members can make proposals in this group")
    method = inst_mod.charter_of(inst).decision_rule
    if method not in e.cfg.governance.allowed_methods:
        raise Reject(R.NOT_PERMITTED, f"voting method {method} is not allowed in this run")
    open_here = sum(
        1
        for g in e.state.gov_proposals.values()
        if g.institution_id == inst.institution_id and g.status == "open"
    )
    if open_here >= e.cfg.governance.max_open_proposals_per_scope:
        raise Reject(R.RATE_LIMITED, "too many open proposals in this group")
    validate_effect(e, inst, params.kind, params.effect)
    eligible = eligible_voters(inst, method)
    if not eligible:
        raise Reject(R.NOT_PERMITTED, "nobody is eligible to decide (no office holders)")
    closes_in = max(params.voting.closes_in, e.cfg.governance.min_voting_ticks)
    pid = e.new_id("gprop")
    gp = GovProposalState(
        proposal_id=pid,
        institution_id=inst.institution_id,
        author=p.agent_id,
        kind=params.kind,
        text=params.text,
        effect=params.effect.model_dump(mode="json", exclude_none=True),
        method=method,
        quorum=params.voting.quorum,
        ballot=params.voting.ballot,
        eligible=eligible,
        opened_tick=e.state.tick,
        closes_at_tick=e.state.tick + closes_in,
    )
    e.state.gov_proposals[pid] = gp
    e.emit(
        "governance.proposal_created",
        GovProposalCreated(
            proposal_id=pid,
            scope=GovernanceScope(kind="institution", id=inst.institution_id),
            kind=params.kind,
            text=params.text,
            effect=params.effect,
            voting=VotingSpec(
                method=method,
                quorum=params.voting.quorum,
                closes_in=closes_in,
                ballot=params.voting.ballot,
            ),
            closes_at_tick=gp.closes_at_tick,
        ),
        actor=agent_actor(p.agent_id),
        subject=subject(inst.institution_id),
        correlation_id=pid,
    )
    return Result()


def do_vote(e: WorldEngine, p: ActionProposal, params: GovernanceVoteParams) -> Result:
    _require_enabled(e)
    gp = e.state.gov_proposals.get(params.proposal_id)
    if gp is None:
        raise Reject(R.TARGET_UNAVAILABLE, "no such proposal")
    if gp.status != "open" or e.state.tick > gp.closes_at_tick:
        raise Reject(R.EXPIRED, "voting on this proposal has closed")
    if p.agent_id not in gp.eligible:
        raise Reject(R.NOT_PERMITTED, "you are not eligible to vote on this proposal")
    if p.agent_id in gp.votes and not e.cfg.governance.allow_revote:
        raise Reject(R.NOT_PERMITTED, "you have already voted")
    gp.votes[p.agent_id] = params.choice
    secret = gp.ballot == "secret"
    e.emit(
        "governance.vote_cast",
        VoteCast(proposal_id=gp.proposal_id, voter_id=p.agent_id, choice=params.choice),
        actor=agent_actor(p.agent_id),
        subject=subject(gp.institution_id),
        visibility="observer" if secret else "town",  # secret choices are for research only
        correlation_id=gp.proposal_id,
    )
    return Result()


# ---------------------------------------------------------------- enactment
def _rule_from(e: WorldEngine, inst: InstitutionState, gp: GovProposalState, spec: RuleSpec) -> WorldRule:
    eff, where = spec.effect, spec.applies_to
    return WorldRule(
        rule_id=e.new_id("rule"),
        action_type=where.action_type.value if where.action_type else None,
        location=where.location,
        resource=where.resource,
        kind=eff.kind,
        text=gp.text[:200],
        source=f"governance:{gp.proposal_id}",
        scope_id=inst.institution_id,
        reach="town" if inst.scope == "town" else "members",
        effect_resource=eff.resource,
        amount=eff.amount,
        percent=eff.percent,
        to=eff.to or inst.institution_id,
        period_ticks=eff.period_ticks,
        active_from_tick=e.state.tick + e.cfg.governance.rule_activation_delay,
    )


def enact(e: WorldEngine, inst: InstitutionState, gp: GovProposalState) -> str | None:
    """Apply a passed proposal. Returns why it could not be applied, or None."""
    eff = GovernanceEffect.model_validate(gp.effect)
    iid = inst.institution_id
    if gp.kind == "rule" and eff.rule is not None:
        rule = _rule_from(e, inst, gp, eff.rule)
        e.state.rules.append(rule)
        e.emit(
            "governance.rule_enacted",
            RuleEvent(
                rule_id=rule.rule_id,
                proposal_id=gp.proposal_id,
                rule=eff.rule,
                active_from_tick=rule.active_from_tick,
            ),
            subject=subject(iid),
            correlation_id=gp.proposal_id,
        )
    elif gp.kind == "repeal_rule":
        old_rule = next(
            (r for r in e.state.rules if r.rule_id == eff.repeal_rule_id and r.active_until_tick is None),
            None,
        )
        if old_rule is None:
            return "the rule was already repealed"
        old_rule.active_until_tick = e.state.tick
        e.emit(
            "governance.rule_repealed",
            RuleEvent(rule_id=old_rule.rule_id, proposal_id=gp.proposal_id),
            subject=subject(iid),
            correlation_id=gp.proposal_id,
        )
    elif gp.kind == "amend_charter" and eff.charter is not None:
        charter = Charter.model_validate(eff.charter)
        inst_mod.apply_charter(e, inst, charter)
        e.emit(
            "institution.amended",
            InstitutionAmended(institution_id=iid, charter=charter, proposal_id=gp.proposal_id),
            subject=subject(iid),
            correlation_id=gp.proposal_id,
        )
    elif gp.kind == "assign_office":
        office = next((o for o in inst_mod.charter_of(inst).offices if o.office_id == eff.office_id), None)
        if office is None or eff.candidate_id not in inst.members:
            return "the office or the candidate no longer exists"
        assert eff.candidate_id is not None
        if office.office_id in inst.offices:
            old = inst.offices.pop(office.office_id)
            e.emit(
                "governance.office_vacated",
                OfficeEvent(scope_id=iid, office_id=office.office_id, holder_id=old.agent_id),
                subject=subject(iid),
            )
        until = e.state.tick + office.term_ticks if office.term_ticks else None
        inst.offices[office.office_id] = OfficeHolder(
            agent_id=eff.candidate_id, since_tick=e.state.tick, until_tick=until
        )
        e.emit(
            "governance.office_assigned",
            OfficeEvent(scope_id=iid, office_id=office.office_id, holder_id=eff.candidate_id),
            subject=subject(iid),
            correlation_id=gp.proposal_id,
        )
    elif gp.kind == "remove_office_holder":
        if eff.office_id not in inst.offices:
            return "nobody holds that office any more"
        old = inst.offices.pop(eff.office_id)
        e.emit(
            "governance.office_vacated",
            OfficeEvent(scope_id=iid, office_id=eff.office_id, holder_id=old.agent_id),
            subject=subject(iid),
            correlation_id=gp.proposal_id,
        )
    elif gp.kind == "spend" and eff.spend and eff.spend_to:
        return inst_mod.pay_out(e, inst, eff.spend_to, dict(eff.spend), gp.proposal_id, gp.author)
    elif gp.kind == "dissolve":
        inst_mod.dissolve(e, inst, "dissolved by vote", gp.author)
    elif gp.kind == "admit_member" and eff.member_id:
        a = e.state.agents.get(eff.member_id)
        if eff.member_id in inst.members or a is None or a.identity.status == "removed":
            return "that person cannot be admitted any more"
        inst_mod.add_member(e, inst, eff.member_id)
        inst_mod._emit_member(e, "institution.member_joined", inst, eff.member_id, gp.author)
    elif gp.kind == "expel_member" and eff.member_id:
        if eff.member_id not in inst.members:
            return "that person is no longer a member"
        inst_mod.remove_member(e, inst, eff.member_id)
        inst_mod._emit_member(e, "institution.member_expelled", inst, eff.member_id, gp.author)
    return None


# ---------------------------------------------------------------- per-tick process
def advance(e: WorldEngine, tick: int) -> None:
    """Office terms end; proposals close (at their closing tick, or when everyone has voted)."""
    for iid in sorted(e.state.institutions):
        inst = e.state.institutions[iid]
        for oid in sorted(inst.offices):
            h = inst.offices[oid]
            if h.until_tick is not None and tick >= h.until_tick:
                del inst.offices[oid]
                e.emit(
                    "governance.office_vacated",
                    OfficeEvent(scope_id=iid, office_id=oid, holder_id=h.agent_id),
                    subject=subject(iid),
                )
    for pid in sorted(e.state.gov_proposals):
        gp = e.state.gov_proposals[pid]
        if gp.status != "open":
            if tick > gp.closes_at_tick + e.tpd * 2:
                del e.state.gov_proposals[pid]
            continue
        if tick < gp.closes_at_tick and not voting.all_voted(gp.eligible, gp.votes):
            continue
        result, tally = voting.decide(gp.method, len(gp.eligible), gp.votes, gp.quorum)
        gp.status = result
        inst = e.state.institutions[gp.institution_id]
        note: str | None = None
        effects: list[Emitted] = []  # enactment events, emitted after the decision
        if result == "passed":
            if inst.status != "active":
                note = "the group no longer exists"
            else:
                outer, e._buf = e._buf, []
                note = enact(e, inst, gp)
                effects, e._buf = e._buf, outer
        e.emit(
            "governance.proposal_decided",
            ProposalDecided(
                proposal_id=pid, result=result, tally=tally, note=f"not applied: {note}" if note else None
            ),
            subject=subject(gp.institution_id),
            correlation_id=pid,
        )
        e._buf.extend(effects)
