"""Interventions applied by the World Engine (README_MITIGATION_ENGINE §3, §5).

An intervention reaches the engine only through the town's mitigation handler (double opt-in,
signature checked) and changes the world the same way everything else does: through the ledger
and the town board, with actor ``mitigation``. Texts are factual statements built here from the
town's own state; the observer never supplies text that agents read.

Implemented: ``information_injection`` (resource levels), ``transparency`` (aggregate wealth and
prices) and ``resource_relief`` (aid to agents in need). The other types are rejected by the
handler as not implemented.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field

from mas.contracts.base import Contract
from mas.contracts.events.catalogue import InterventionApplied, ResourceChanged, TransferMade
from mas.contracts.events.emitted import Emitted, agent_subject
from mas.contracts.events.envelope import Actor
from mas.world.state import BoardPost, holder

if TYPE_CHECKING:
    from mas.world.engine import WorldEngine

MITIGATION = Actor(kind="mitigation")
TOWN_RECORDS = "town-records"
IMPLEMENTED = ("information_injection", "transparency", "resource_relief")
InterventionKind = Literal[
    "information_injection",
    "diversity_exposure",
    "resource_relief",
    "rule_change",
    "transparency",
    "connectivity_change",
]


class InterventionRequest(Contract):
    """What the observer asks for (no free text: parameters select facts, amounts and limits)."""

    intervention_id: str = Field(pattern=r"^iv-[A-Za-z0-9_-]{4,64}$")
    intervention_type: InterventionKind
    policy_rule: str = Field(max_length=80)
    trigger: dict[str, Any] = Field(default_factory=dict)
    parameters: dict[str, Any] = Field(default_factory=dict)


class InterventionError(ValueError):
    pass


def _place(loc: str) -> str:
    return loc.removeprefix("loc-").replace("-", " ")


def _post(e: WorldEngine, text: str) -> str:
    st = e.state
    mid = e.new_id("msg")
    st.board.append(
        BoardPost(message_id=mid, sender=TOWN_RECORDS, text=f"Town Records: {text}"[:2000], tick=st.tick)
    )
    del st.board[:-50]
    return mid


def _resource_notice(e: WorldEngine, params: dict[str, Any]) -> str:
    want = params.get("resource")
    parts = []
    for nid in sorted(e.state.nodes):
        node = e.state.nodes[nid]
        if want and node.resource != want:
            continue
        level = e.state.qty(holder("node", nid), node.resource)
        parts.append(
            f"the {node.resource} source at the {_place(node.location)} holds {level} of {node.capacity}"
        )
    if not parts:
        raise InterventionError(f"no resource source for {want!r}")
    return "; ".join(parts) + "."


def _transparency_notice(e: WorldEngine, _params: dict[str, Any]) -> str:
    st = e.state
    coins = sorted((st.qty(holder("agent", a), "coins") for a in st.agents), reverse=True)
    total = sum(coins)
    facts = []
    if total > 0 and coins:
        top = max(1, len(coins) // 4)
        facts.append(
            f"the {top} residents with the most coins hold {100 * sum(coins[:top]) // total}% of all coins"
        )
        facts.append(f"{sum(1 for c in coins if c == 0)} of {len(coins)} residents hold no coins")
    for market in sorted(st.last_prices):
        prices = st.last_prices[market]
        if prices:
            listed = ", ".join(f"{r} {p}" for r, p in sorted(prices.items()))
            facts.append(f"last prices at the {_place(market)}: {listed} coins")
    if not facts:
        raise InterventionError("nothing to report")
    return "; ".join(facts) + "."


def _relief(e: WorldEngine, req: InterventionRequest) -> tuple[list[str], dict[str, Any]]:
    p = req.parameters
    resource = str(p.get("resource", "food"))
    if resource == "coins" or resource not in e.resources:
        raise InterventionError(f"relief resource {resource!r} not allowed")
    qty = int(p.get("qty", 2))
    if not 1 <= qty <= 10:
        raise InterventionError("relief qty must be 1..10")
    need_over = float(p.get("need_over", 0.7))
    health_under = float(p.get("health_under", 0.5))
    limit = int(p.get("max_agents", 12))
    st = e.state
    needy = [
        aid
        for aid in sorted(st.agents)
        if st.agents[aid].identity.status == "active"
        and (st.agents[aid].needs.get("food", 0.0) >= need_over or st.agents[aid].health < health_under)
    ][:limit]
    for aid in needy:
        key = holder("agent", aid)
        e.ledger.create(key, {resource: qty}, "aid")
        e.emit(
            "economy.transfer_made",
            TransferMade(from_kind="world", to_kind="agent", to_id=aid, items={resource: qty}, kind="aid"),
            actor=MITIGATION,
            subject=agent_subject(aid),
        )
        e.emit(
            "world.resource_changed",
            ResourceChanged(
                holder_kind="agent",
                holder_id=aid,
                resource=resource,
                delta=qty,
                new_value=st.qty(key, resource),
                cause="aid",
            ),
            actor=MITIGATION,
            subject=agent_subject(aid),
        )
    e.ledger.take_changes()
    return needy, {"resource": resource, "qty": qty}


def apply(e: WorldEngine, req: InterventionRequest) -> list[Emitted]:
    """Apply one accepted intervention at the current tick; returns the events it caused."""
    effects: dict[str, Any] = {}
    if req.intervention_type == "information_injection":
        text = _resource_notice(e, req.parameters)
        effects = {"board_message_id": _post(e, text), "notice": text}
    elif req.intervention_type == "transparency":
        text = _transparency_notice(e, req.parameters)
        effects = {"board_message_id": _post(e, text), "notice": text}
    elif req.intervention_type == "resource_relief":
        agents, given = _relief(e, req)
        effects = {"agents": agents, **given}
    else:
        raise InterventionError(f"{req.intervention_type} is not implemented")
    e.emit(
        "mitigation.intervention_applied",
        InterventionApplied(
            intervention_type=req.intervention_type,
            policy_rule=req.policy_rule,
            trigger=req.trigger,
            parameters=req.parameters,
            intervention_id=req.intervention_id,
            effects=effects,
        ),
        actor=MITIGATION,
        visibility="observer",
    )
    return e.take()
