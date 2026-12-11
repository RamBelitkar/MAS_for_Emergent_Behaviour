"""Rule enforcement during resolution (README_WORLD_ENGINE §6, README_GOVERNANCE §7).

A rule applies to an action when it is active, its scope (action type, location of the actor,
resource named in the parameters) matches, and the actor is within its reach: everyone for
world rules and rules of a town-scope institution, members only for other institutions.
``wait`` is never ruled.

Before the handler: ``forbid``, ``require`` (membership) and ``limit`` can reject the action
(``forbidden_by_rule``, with a ``governance.violation_attempted`` event); a ``fee`` the actor
cannot pay rejects it (``insufficient_resources``). Fees are taken before the handler and
refunded if the handler rejects. After the handler: ``tax`` takes a percentage (rounded down)
of what the actor gained of the taxed resource in this action, ``reward`` pays from the
institution's store if it can, and ``limit`` counts the use.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from mas.contracts.actions import ActionProposal, ActionType, RejectionReason
from mas.contracts.events.catalogue import SanctionApplied, ViolationAttempted
from mas.contracts.events.emitted import Emitted, agent_actor, agent_subject
from mas.world.state import WorldRule, WorldState, holder

R = RejectionReason


def action_resources(params: dict[str, Any]) -> set[str]:
    out: set[str] = set()
    if isinstance(params.get("resource"), str):
        out.add(params["resource"])
    for key in ("items", "offer", "request"):
        if isinstance(params.get(key), dict):
            out |= set(params[key])
    return out


def in_reach(state: WorldState, rule: WorldRule, agent_id: str) -> bool:
    if rule.reach == "town" or rule.scope_id is None:
        return True
    inst = state.institutions.get(rule.scope_id)
    return inst is not None and inst.status == "active" and agent_id in inst.members


def applies(state: WorldState, rule: WorldRule, p: ActionProposal, location: str) -> bool:
    if p.action_type is ActionType.WAIT or not rule.active(state.tick):
        return False
    if rule.action_type not in (None, p.action_type.value):
        return False
    if rule.location not in (None, location):
        return False
    if rule.resource is not None and rule.resource not in action_resources(p.parameters):
        return False
    return in_reach(state, rule, p.agent_id)


def describe(state: WorldState, rule: WorldRule, names: dict[str, str] | None = None) -> str:
    """Machine summary of a rule for observations (internal action names; translate for agents)."""
    what = rule.action_type or "any action"
    where = f" at {rule.location}" if rule.location else ""
    res = f" involving {rule.resource}" if rule.resource else ""
    group = state.institutions.get(rule.to or "") if rule.to else None
    gname = f"{group.name} ({group.institution_id})" if group else "the group"
    if rule.kind == "forbid":
        head = f"forbidden: {what}{where}{res}"
    elif rule.kind == "require":
        head = f"{what}{where}{res} only for members of {gname}"
    elif rule.kind == "limit":
        head = f"at most {rule.amount} x {what}{where}{res} per {rule.period_ticks} ticks"
    elif rule.kind == "fee":
        head = f"fee of {rule.amount} {rule.effect_resource} to {gname} for {what}{where}"
    elif rule.kind == "tax":
        head = f"{rule.percent:g}% of {rule.effect_resource} gained by {what}{where} goes to {gname}"
    else:
        head = f"reward of {rule.amount} {rule.effect_resource} from {gname} for {what}{where}{res}"
    who = "" if rule.reach == "town" else " (applies to members)"
    when = f" from tick {rule.active_from_tick}" if rule.active_from_tick > state.tick else ""
    text = f" - {rule.text}" if rule.text else ""
    return f"{head}{who}{when}{text}"[:300]


class RuleRejection(Exception):
    def __init__(self, reason: RejectionReason, text: str, events: list[Emitted]) -> None:
        super().__init__(text)
        self.reason, self.text, self.events = reason, text, events


@dataclass
class Pending:
    fees: list[tuple[WorldRule, dict[str, int]]] = field(default_factory=list)
    after: list[WorldRule] = field(default_factory=list)


def _violation(rule: WorldRule, p: ActionProposal) -> Emitted:
    return Emitted(
        "governance.violation_attempted",
        ViolationAttempted(rule_id=rule.rule_id, agent_id=p.agent_id, action_type=p.action_type),
        agent_actor(p.agent_id),
        agent_subject(p.agent_id),
    )


def check(state: WorldState, p: ActionProposal, location: str) -> Pending:
    """Rules that apply to this action: reject now, or return what to do around the handler."""
    pending = Pending()
    for rule in sorted(state.rules, key=lambda r: r.rule_id):
        if not applies(state, rule, p, location):
            continue
        if rule.kind == "forbid":
            raise RuleRejection(
                R.FORBIDDEN_BY_RULE, rule.text or "forbidden by a rule", [_violation(rule, p)]
            )
        if rule.kind == "require":
            inst = state.institutions.get(rule.to or "")
            if inst is None or inst.status != "active" or p.agent_id not in inst.members:
                raise RuleRejection(R.FORBIDDEN_BY_RULE, "only members may do this", [_violation(rule, p)])
        elif rule.kind == "limit":
            since = state.tick - (rule.period_ticks or 1)
            used = [t for t in state.rule_usage.get(rule.rule_id, {}).get(p.agent_id, []) if t > since]
            if len(used) >= (rule.amount or 0):
                raise RuleRejection(R.FORBIDDEN_BY_RULE, "limit reached for now", [_violation(rule, p)])
            pending.after.append(rule)
        elif rule.kind == "fee":
            inst = state.institutions.get(rule.to or "")
            res = rule.effect_resource
            if inst is None or inst.status != "active" or not res or not rule.amount:
                continue
            items = {res: rule.amount}
            have = state.qty(holder("agent", p.agent_id), res)
            already = sum(q.get(res, 0) for _, q in pending.fees)
            if have - already < rule.amount:
                raise RuleRejection(
                    R.INSUFFICIENT_RESOURCES, f"cannot pay the fee of {rule.amount} {res}", []
                )
            pending.fees.append((rule, items))
        else:  # tax, reward
            pending.after.append(rule)
    return pending


def sanction(rule: WorldRule, agent_id: str, kind: str, items: dict[str, int]) -> Emitted:
    return Emitted(
        "governance.sanction_applied",
        SanctionApplied(rule_id=rule.rule_id, target_id=agent_id, effect={"kind": kind, "items": items}),
        agent_actor(agent_id),
        agent_subject(agent_id),
    )


def gained(changes: list[Any], agent_id: str, resource: str) -> int:
    """Net amount of ``resource`` the agent gained over the action's ledger changes."""
    delta = 0
    for c in changes:
        if c.holder_kind == "agent" and c.holder_id == agent_id and c.field == resource:
            delta += int(c.new) - int(c.old)
    return delta


def tax_amount(gain: int, percent: float) -> int:
    return math.floor(gain * percent / 100) if gain > 0 else 0
