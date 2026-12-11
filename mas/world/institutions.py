"""Institutions: organisations agents create (README_INSTITUTIONS).

The world offers generic building blocks (propose, found, join, contribute, spend, ...); agents
choose what to build. Nothing exists at tick 0 in baseline runs. The engine enforces only the
charter's structured fields; name, kind and purpose are the agents' free text.

Authority (README_GOVERNANCE §6): a direct action needs a permission. If some office in the
charter carries that permission, only holders of such an office have it. Otherwise founders
have it under the ``founder`` decision rule and office holders under ``office_holder``; under
voting rules the change must go through a proposal (``governance.propose``).
"""

from __future__ import annotations

import math

from mas.contracts.actions import (
    ActionProposal,
    Charter,
    InstitutionAmendParams,
    InstitutionItemsParams,
    InstitutionMemberParams,
    InstitutionProposeParams,
    InstitutionRefParams,
    InstitutionSpendParams,
    RejectionReason,
)
from mas.contracts.events.catalogue import (
    InstitutionAmended,
    InstitutionDissolved,
    InstitutionFlow,
    InstitutionFounded,
    InstitutionProposed,
    MembershipChanged,
    OfficeEvent,
    ProposalDecided,
    RuleEvent,
    Transfer,
)
from mas.contracts.events.emitted import agent_actor
from mas.contracts.events.envelope import Subject
from mas.world.engine import Reject, Result, WorldEngine
from mas.world.state import InstitutionState, MemberState, holder

R = RejectionReason

# Permissions an office can carry (README_GOVERNANCE §5).
PERMISSIONS = ("treasury.transfer", "member.invite", "member.expel", "charter.amend", "dissolve")
FORMING_TTL_DAYS = 2  # a proposed institution that is not founded within this many days lapses


def treasury_key(iid: str) -> str:
    return holder("institution", iid)


def subject(iid: str) -> Subject:
    return Subject(kind="institution", id=iid)


def charter_of(inst: InstitutionState) -> Charter:
    return Charter.model_validate(inst.charter)


def is_member(inst: InstitutionState, agent_id: str) -> bool:
    return agent_id in inst.members


def current_founders(inst: InstitutionState) -> list[str]:
    return [f for f in inst.founders if f in inst.members]


def office_holders(inst: InstitutionState) -> set[str]:
    return {h.agent_id for h in inst.offices.values() if h.agent_id in inst.members}


def holders_with(inst: InstitutionState, permission: str) -> set[str]:
    granting = {o.office_id for o in charter_of(inst).offices if permission in o.permissions}
    return {h.agent_id for oid, h in inst.offices.items() if oid in granting and h.agent_id in inst.members}


def may(inst: InstitutionState, agent_id: str, permission: str) -> bool:
    """Whether ``agent_id`` may use ``permission`` directly, without a proposal."""
    if inst.status != "active" or agent_id not in inst.members:
        return False
    charter = charter_of(inst)
    if any(permission in o.permissions for o in charter.offices):
        return agent_id in holders_with(inst, permission)
    if charter.decision_rule == "founder":
        return agent_id in inst.founders
    if charter.decision_rule == "office_holder":
        return agent_id in office_holders(inst)
    return (
        permission == "member.invite"
    )  # any member may invite when no office or founder rule says otherwise


def memberships(e: WorldEngine, agent_id: str) -> list[InstitutionState]:
    """Forming or active institutions the agent belongs to."""
    return [
        i
        for _, i in sorted(e.state.institutions.items())
        if i.status != "dissolved" and agent_id in i.members
    ]


def town_institution(e: WorldEngine) -> InstitutionState | None:
    return next(
        (i for _, i in sorted(e.state.institutions.items()) if i.scope == "town" and i.status == "active"),
        None,
    )


def founders_needed(e: WorldEngine, inst: InstitutionState) -> int:
    need = e.cfg.institutions.min_founders
    if inst.scope == "town":
        residents = sum(1 for a in e.state.agents.values() if a.identity.status != "removed")
        need = max(need, math.ceil(e.cfg.institutions.town_scope_quorum * residents))
    return need


def validate_charter(e: WorldEngine, charter: Charter) -> None:
    if charter.decision_rule not in e.cfg.institutions.decision_rules:
        raise Reject(R.NOT_PERMITTED, f"decision rule {charter.decision_rule} is not allowed in this run")
    ids = [o.office_id for o in charter.offices]
    if len(ids) != len(set(ids)):
        raise Reject(R.INVALID_PARAMETERS, "office ids must be unique")
    for o in charter.offices:
        unknown = sorted(set(o.permissions) - set(PERMISSIONS))
        if unknown:
            raise Reject(
                R.INVALID_PARAMETERS, f"unknown permission {unknown[0]}; use {', '.join(PERMISSIONS)}"
            )
    if charter.dues:
        unknown = sorted(set(charter.dues) - set(e.resources))
        if unknown:
            raise Reject(R.INVALID_PARAMETERS, f"unknown resource {unknown[0]}")
        if charter.dues_period_ticks is None:
            raise Reject(R.INVALID_PARAMETERS, "dues need dues_period_ticks")
    if charter.rules:
        raise Reject(R.INVALID_PARAMETERS, "rules are made by proposals, not in the charter")


def _get(e: WorldEngine, iid: str, *, active: bool = False) -> InstitutionState:
    inst = e.state.institutions.get(iid)
    if inst is None or inst.status == "dissolved":
        raise Reject(R.TARGET_UNAVAILABLE, "no such group")
    if active and inst.status != "active":
        raise Reject(R.NOT_PERMITTED, "the group has not been founded yet")
    return inst


def _require_enabled(e: WorldEngine) -> None:
    if not e.cfg.institutions.enabled:
        raise Reject(R.NOT_PERMITTED, "groups are disabled in this run")


def _check_capacity(e: WorldEngine, agent_id: str) -> None:
    if len(memberships(e, agent_id)) >= e.cfg.institutions.max_per_agent:
        raise Reject(R.NOT_PERMITTED, f"you belong to {e.cfg.institutions.max_per_agent} groups already")


def _living_agent(e: WorldEngine, agent_id: str) -> None:
    a = e.state.agents.get(agent_id)
    if a is None or a.identity.status == "removed":
        raise Reject(R.TARGET_UNAVAILABLE, f"no such person {agent_id}")


def _emit_member(e: WorldEngine, event_type: str, inst: InstitutionState, agent_id: str, actor: str) -> None:
    e.emit(
        event_type,
        MembershipChanged(institution_id=inst.institution_id, agent_id=agent_id),
        actor=agent_actor(actor),
        subject=subject(inst.institution_id),
    )


def vacate_offices(e: WorldEngine, inst: InstitutionState, agent_id: str | None = None) -> None:
    """Vacate the offices ``agent_id`` holds (all offices if None)."""
    for oid in sorted(inst.offices):
        h = inst.offices[oid]
        if agent_id is None or h.agent_id == agent_id:
            del inst.offices[oid]
            e.emit(
                "governance.office_vacated",
                OfficeEvent(scope_id=inst.institution_id, office_id=oid, holder_id=h.agent_id),
                subject=subject(inst.institution_id),
            )


def remove_member(e: WorldEngine, inst: InstitutionState, agent_id: str) -> None:
    vacate_offices(e, inst, agent_id)
    inst.members.pop(agent_id, None)


def add_member(e: WorldEngine, inst: InstitutionState, agent_id: str, role: str = "member") -> None:
    inst.members[agent_id] = MemberState(role=role, joined_tick=e.state.tick)  # type: ignore[arg-type]
    if agent_id in inst.invitees:
        inst.invitees.remove(agent_id)
    if agent_id in inst.applicants:
        inst.applicants.remove(agent_id)


def apply_charter(e: WorldEngine, inst: InstitutionState, charter: Charter) -> None:
    keep = {o.office_id for o in charter.offices}
    for oid in sorted(set(inst.offices) - keep):
        h = inst.offices.pop(oid)
        e.emit(
            "governance.office_vacated",
            OfficeEvent(scope_id=inst.institution_id, office_id=oid, holder_id=h.agent_id),
            subject=subject(inst.institution_id),
        )
    inst.charter = charter.model_dump(mode="json")


def shares(items: dict[str, int], weights: dict[str, int]) -> dict[str, dict[str, int]]:
    """Split items over agents in proportion to weights (largest remainder; ties by agent id)."""
    agents = sorted(weights)
    total = sum(weights.values())
    if total <= 0:
        weights = dict.fromkeys(agents, 1)
        total = len(agents)
    out: dict[str, dict[str, int]] = {a: {} for a in agents}
    for res, qty in sorted(items.items()):
        exact = {a: qty * weights[a] / total for a in agents}
        base = {a: math.floor(x) for a, x in exact.items()}
        left = qty - sum(base.values())
        for a in sorted(agents, key=lambda a: (-(exact[a] - base[a]), a))[:left]:
            base[a] += 1
        for a, q in base.items():
            if q:
                out[a][res] = q
    return {a: v for a, v in out.items() if v}


def dissolve(e: WorldEngine, inst: InstitutionState, reason: str, actor: str | None = None) -> None:
    """Close an institution: treasury back to members pro rata to contributions (conservation holds),
    open proposals closed, its rules repealed, offices vacated."""
    iid = inst.institution_id
    key = treasury_key(iid)
    treasury = e.state.items(key)
    transfers: list[Transfer] = []
    if treasury and inst.members:
        weights = {a: m.contributed for a, m in inst.members.items()}
        for aid, items in shares(treasury, weights).items():
            e.ledger.move(key, holder("agent", aid), items)
            transfers.append(Transfer(from_id=iid, to_id=aid, items=items))
    for pid in sorted(e.state.gov_proposals):
        gp = e.state.gov_proposals[pid]
        if gp.institution_id == iid and gp.status == "open":
            gp.status = "failed"
            e.emit(
                "governance.proposal_decided",
                ProposalDecided(proposal_id=pid, result="failed", tally={}, note="the group was dissolved"),
                subject=subject(iid),
            )
    for rule in e.state.rules:
        if rule.scope_id == iid and rule.active_until_tick is None:
            rule.active_until_tick = e.state.tick
            e.emit("governance.rule_repealed", RuleEvent(rule_id=rule.rule_id), subject=subject(iid))
    vacate_offices(e, inst)
    inst.status = "dissolved"
    inst.closed_tick = e.state.tick
    e.emit(
        "institution.dissolved",
        InstitutionDissolved(institution_id=iid, reason=reason, distribution=transfers),
        actor=agent_actor(actor) if actor else agent_actor(inst.proposer),
        subject=subject(iid),
    )


# ---------------------------------------------------------------- action handlers
def do_propose(e: WorldEngine, p: ActionProposal, params: InstitutionProposeParams) -> Result:
    _require_enabled(e)
    if params.scope not in e.cfg.institutions.allowed_scopes:
        raise Reject(R.NOT_PERMITTED, f"scope {params.scope} is not allowed in this run")
    validate_charter(e, params.charter)
    if params.scope == "town" and any(
        i.scope == "town" and i.status != "dissolved" for i in e.state.institutions.values()
    ):
        raise Reject(R.NOT_PERMITTED, "a town-wide group already exists or is forming")
    for inv in params.invitees:
        if inv == p.agent_id:
            raise Reject(R.INVALID_PARAMETERS, "you cannot invite yourself")
        _living_agent(e, inv)
    _check_capacity(e, p.agent_id)
    iid = e.new_id(f"inst-{e.town_id}")
    inst = InstitutionState(
        institution_id=iid,
        name=params.name,
        kind=params.kind,
        purpose=params.purpose,
        scope=params.scope,
        charter=params.charter.model_dump(mode="json"),
        proposer=p.agent_id,
        founders=[p.agent_id],
        invitees=sorted(set(params.invitees)),
        proposed_tick=e.state.tick,
    )
    add_member(e, inst, p.agent_id, "founder")
    e.state.institutions[iid] = inst
    e.emit(
        "institution.proposed",
        InstitutionProposed(
            institution_id=iid,
            name=params.name,
            kind=params.kind,
            purpose=params.purpose,
            scope=params.scope,
            charter=params.charter,
            invitees=inst.invitees,
        ),
        actor=agent_actor(p.agent_id),
        subject=subject(iid),
    )
    return Result()


def do_found(e: WorldEngine, p: ActionProposal, params: InstitutionRefParams) -> Result:
    _require_enabled(e)
    inst = _get(e, params.institution_id)
    if inst.status != "forming":
        raise Reject(R.TARGET_UNAVAILABLE, "the group is already founded")
    if inst.proposer != p.agent_id:
        raise Reject(R.NOT_PERMITTED, "only the person who proposed the group can found it")
    need = founders_needed(e, inst)
    if len(inst.founders) < need:
        raise Reject(R.NOT_PERMITTED, f"needs {need} founders, has {len(inst.founders)}")
    if inst.scope == "town" and town_institution(e) is not None:
        raise Reject(R.NOT_PERMITTED, "a town-wide group already exists")
    inst.status = "active"
    inst.founded_tick = e.state.tick
    inst.last_dues_tick = e.state.tick
    inst.invitees = []
    e.emit(
        "institution.founded",
        InstitutionFounded(institution_id=inst.institution_id, founders=list(inst.founders)),
        actor=agent_actor(p.agent_id),
        subject=subject(inst.institution_id),
    )
    return Result()


def do_join(e: WorldEngine, p: ActionProposal, params: InstitutionRefParams) -> Result:
    _require_enabled(e)
    inst = _get(e, params.institution_id)
    if is_member(inst, p.agent_id):
        raise Reject(R.INVALID_PARAMETERS, "you are already a member")
    if inst.status == "forming":
        if p.agent_id not in inst.invitees:
            raise Reject(R.NOT_PERMITTED, "you were not invited to found this group")
        _check_capacity(e, p.agent_id)
        add_member(e, inst, p.agent_id, "founder")
        inst.founders.append(p.agent_id)
        _emit_member(e, "institution.member_joined", inst, p.agent_id, p.agent_id)
        return Result()
    membership = charter_of(inst).membership
    if membership == "invite" and p.agent_id not in inst.invitees:
        raise Reject(R.NOT_PERMITTED, "membership is by invitation")
    _check_capacity(e, p.agent_id)
    if membership == "vote":
        if p.agent_id in inst.applicants:
            raise Reject(R.INVALID_PARAMETERS, "you have already applied")
        inst.applicants.append(p.agent_id)  # members decide with an admit_member proposal
        return Result()
    add_member(e, inst, p.agent_id)
    _emit_member(e, "institution.member_joined", inst, p.agent_id, p.agent_id)
    return Result()


def do_leave(e: WorldEngine, p: ActionProposal, params: InstitutionRefParams) -> Result:
    _require_enabled(e)
    inst = _get(e, params.institution_id)
    if not is_member(inst, p.agent_id):
        raise Reject(R.NOT_PERMITTED, "you are not a member")
    if len(inst.members) == 1 or (inst.status == "forming" and inst.proposer == p.agent_id):
        dissolve(
            e, inst, "the last member left" if len(inst.members) == 1 else "the proposer left", p.agent_id
        )
        remove_member(e, inst, p.agent_id)
        return Result()
    remove_member(e, inst, p.agent_id)
    _emit_member(e, "institution.member_left", inst, p.agent_id, p.agent_id)
    return Result()


def do_invite(e: WorldEngine, p: ActionProposal, params: InstitutionMemberParams) -> Result:
    _require_enabled(e)
    inst = _get(e, params.institution_id)
    _living_agent(e, params.agent_id)
    if is_member(inst, params.agent_id):
        raise Reject(R.INVALID_PARAMETERS, "already a member")
    if inst.status == "forming":
        if inst.proposer != p.agent_id:
            raise Reject(R.NOT_PERMITTED, "only the proposer invites founders")
    else:
        if charter_of(inst).membership == "vote":
            raise Reject(R.NOT_PERMITTED, "membership is decided by a vote (admit_member proposal)")
        if not may(inst, p.agent_id, "member.invite"):
            raise Reject(R.NOT_PERMITTED, "you may not invite for this group")
    if params.agent_id not in inst.invitees:
        inst.invitees.append(params.agent_id)
    return Result()


def do_expel(e: WorldEngine, p: ActionProposal, params: InstitutionMemberParams) -> Result:
    _require_enabled(e)
    inst = _get(e, params.institution_id, active=True)
    if params.agent_id == p.agent_id:
        raise Reject(R.INVALID_PARAMETERS, "use leave to leave a group")
    if not is_member(inst, params.agent_id):
        raise Reject(R.TARGET_UNAVAILABLE, "not a member")
    if not may(inst, p.agent_id, "member.expel"):
        raise Reject(R.NOT_PERMITTED, "you may not expel members (an expel_member proposal can)")
    remove_member(e, inst, params.agent_id)
    _emit_member(e, "institution.member_expelled", inst, params.agent_id, p.agent_id)
    return Result()


def contribute(e: WorldEngine, inst: InstitutionState, agent_id: str, items: dict[str, int]) -> None:
    e.ledger.move(holder("agent", agent_id), treasury_key(inst.institution_id), items)
    inst.members[agent_id].contributed += sum(items.values())
    e.emit(
        "institution.contribution_made",
        InstitutionFlow(institution_id=inst.institution_id, agent_id=agent_id, items=items),
        actor=agent_actor(agent_id),
        subject=subject(inst.institution_id),
    )


def do_contribute(e: WorldEngine, p: ActionProposal, params: InstitutionItemsParams) -> Result:
    _require_enabled(e)
    inst = _get(e, params.institution_id, active=True)
    if not is_member(inst, p.agent_id):
        raise Reject(R.NOT_PERMITTED, "you are not a member")
    unknown = sorted(set(params.items) - set(e.resources))
    if unknown:
        raise Reject(R.INVALID_PARAMETERS, f"unknown resource {unknown[0]}")
    if not e.ledger.has(holder("agent", p.agent_id), params.items):
        raise Reject(R.INSUFFICIENT_RESOURCES, "you lack those items")
    contribute(e, inst, p.agent_id, dict(params.items))
    return Result()


def pay_out(
    e: WorldEngine, inst: InstitutionState, to: str, items: dict[str, int], authorised_by: str, actor: str
) -> str | None:
    """Move treasury items to an agent or institution. Returns a problem text, or None when done."""
    if to.startswith("inst-"):
        target = e.state.institutions.get(to)
        if target is None or target.status != "active" or to == inst.institution_id:
            return "the receiving group does not exist"
        dst = treasury_key(to)
    else:
        a = e.state.agents.get(to)
        if a is None or a.identity.status == "removed":
            return f"no such person {to}"
        dst = holder("agent", to)
    if not e.ledger.has(treasury_key(inst.institution_id), items):
        return "the group's store lacks those items"
    e.ledger.move(treasury_key(inst.institution_id), dst, items)
    e.emit(
        "institution.spending_made",
        InstitutionFlow(
            institution_id=inst.institution_id, to_id=to, items=items, authorised_by=authorised_by
        ),
        actor=agent_actor(actor),
        subject=subject(inst.institution_id),
    )
    return None


def do_spend(e: WorldEngine, p: ActionProposal, params: InstitutionSpendParams) -> Result:
    _require_enabled(e)
    inst = _get(e, params.institution_id, active=True)
    if not may(inst, p.agent_id, "treasury.transfer"):
        raise Reject(R.NOT_PERMITTED, "you may not spend from this group's store (a spend proposal can)")
    unknown = sorted(set(params.items) - set(e.resources))
    if unknown:
        raise Reject(R.INVALID_PARAMETERS, f"unknown resource {unknown[0]}")
    if not e.ledger.has(treasury_key(inst.institution_id), params.items):
        raise Reject(R.INSUFFICIENT_RESOURCES, "the group's store lacks those items")
    problem = pay_out(e, inst, params.to, dict(params.items), p.agent_id, p.agent_id)
    if problem:
        raise Reject(R.TARGET_UNAVAILABLE, problem)
    return Result()


def do_amend(e: WorldEngine, p: ActionProposal, params: InstitutionAmendParams) -> Result:
    _require_enabled(e)
    inst = _get(e, params.institution_id, active=True)
    if not may(inst, p.agent_id, "charter.amend"):
        raise Reject(R.NOT_PERMITTED, "you may not change the charter (an amend_charter proposal can)")
    validate_charter(e, params.charter)
    apply_charter(e, inst, params.charter)
    e.emit(
        "institution.amended",
        InstitutionAmended(institution_id=inst.institution_id, charter=params.charter),
        actor=agent_actor(p.agent_id),
        subject=subject(inst.institution_id),
    )
    return Result()


def do_dissolve(e: WorldEngine, p: ActionProposal, params: InstitutionRefParams) -> Result:
    _require_enabled(e)
    inst = _get(e, params.institution_id)
    if inst.status == "forming":
        if inst.proposer != p.agent_id:
            raise Reject(R.NOT_PERMITTED, "only the proposer can call off a forming group")
    elif not may(inst, p.agent_id, "dissolve"):
        raise Reject(R.NOT_PERMITTED, "you may not dissolve this group (a dissolve proposal can)")
    dissolve(e, inst, "dissolved by a member decision", p.agent_id)
    return Result()


# ---------------------------------------------------------------- per-tick process
def advance(e: WorldEngine, tick: int) -> None:
    """Dues collection and lapse of groups that were never founded."""
    for iid in sorted(e.state.institutions):
        inst = e.state.institutions[iid]
        if inst.status == "forming" and tick - inst.proposed_tick > FORMING_TTL_DAYS * e.tpd:
            dissolve(e, inst, "not founded in time")
            continue
        if inst.status != "active":
            continue
        charter = charter_of(inst)
        if not charter.dues or not charter.dues_period_ticks or inst.last_dues_tick is None:
            continue
        if tick - inst.last_dues_tick < charter.dues_period_ticks:
            continue
        inst.last_dues_tick = tick
        for aid in sorted(inst.members):
            if e.ledger.has(holder("agent", aid), charter.dues):
                contribute(e, inst, aid, dict(charter.dues))
            else:
                inst.members[aid].dues_arrears += 1
