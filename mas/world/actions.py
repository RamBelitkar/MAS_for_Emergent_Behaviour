"""Action handlers (README_WORLD_ENGINE §3).

A handler validates first and changes state only after every check passed, so a rejection
never leaves a half-applied action. It raises :class:`Reject` with a fixed reason code.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from mas.contracts.actions import (
    ActionProposal,
    ActionType,
    BuildParams,
    Change,
    CommitmentFulfilParams,
    CommitmentMakeParams,
    CommunicationParams,
    CraftParams,
    EatParams,
    ExploreParams,
    GatherParams,
    GiveParams,
    MigrateParams,
    MoveParams,
    RejectionReason,
    RepairParams,
    ResearchParams,
    RestParams,
    StealParams,
    TradeProposeParams,
    TxRefParams,
)
from mas.contracts.base import Contract
from mas.contracts.events.catalogue import (
    CommitmentMade,
    CommitmentResolved,
    ItemsProducedOrConsumed,
    MessageSent,
    StructureEvent,
    TheftEvent,
    TradeAborted,
    TradeCommitted,
    TradeProposalSent,
    TradeResponse,
    Transfer,
    TransferMade,
)
from mas.contracts.events.emitted import agent_actor, agent_subject
from mas.contracts.events.envelope import Subject
from mas.world import clock, crosstown, governance, institutions
from mas.world.engine import Reject, Result, WorldEngine
from mas.world.market import market_cancel, market_order
from mas.world.state import (
    Activity,
    AgentState,
    BoardPost,
    CommitmentState,
    InboxEntry,
    TradeState,
    holder,
)

R = RejectionReason

# Structures (README_WORLD_SIMULATION §6). Costs are consumed at the start; tools are needed (except for a
# workshop, where tools are first made), not used up.
STRUCTURES: dict[str, dict[str, Any]] = {
    "house": {"cost": {"wood": 10, "stone": 5}, "ticks": 6, "needs_tools": True},
    "workshop": {
        "cost": {"wood": 8, "stone": 4},
        "ticks": 8,
        "needs_tools": False,
    },  # breaks the tools/workshop loop
    "oven": {"cost": {"stone": 6, "wood": 2}, "ticks": 4, "needs_tools": True},
    "storage": {"cost": {"wood": 6}, "ticks": 4, "needs_tools": True},
    "market_stall": {"cost": {"wood": 4}, "ticks": 3, "needs_tools": True},
}
REPAIR_COST = {"wood": 2}
REPAIR_AMOUNT = 0.3
FOOD_PER_UNIT = 0.25
HEALTH_PER_MEDICINE = 0.3
EXPLORE_TICKS = 3
RESEARCH_TICKS = 4
SOCIAL_RELIEF = 0.3

Handler = Callable[[WorldEngine, ActionProposal, Any], Result]


def _agent(e: WorldEngine, p: ActionProposal) -> AgentState:
    return e.state.agents[p.agent_id]


def _key(agent_id: str) -> str:
    return holder("agent", agent_id)


def _check_resources(e: WorldEngine, items: dict[str, int]) -> None:
    unknown = sorted(set(items) - set(e.resources))
    if unknown:
        raise Reject(R.INVALID_PARAMETERS, f"unknown resource {unknown[0]}")


def _require_items(e: WorldEngine, key: str, items: dict[str, int], who: str = "you") -> None:
    if not e.ledger.has(key, items):
        missing = sorted(r for r, q in items.items() if e.state.qty(key, r) < q)
        raise Reject(R.INSUFFICIENT_RESOURCES, f"{who} lack {', '.join(missing)}")


def _target_agent(e: WorldEngine, p: ActionProposal, target: str) -> AgentState:
    other = e.state.agents.get(target)
    if other is None or target == p.agent_id or other.identity.status == "removed":
        raise Reject(R.TARGET_UNAVAILABLE, "no such agent here")
    return other


def _require_co_located(e: WorldEngine, a: str, b: str) -> None:
    if not e.co_located(a, b):
        raise Reject(R.UNREACHABLE, "the other agent is not at your location")


def _learn(e: WorldEngine, agent: AgentState, skill: str | None) -> None:
    if not skill:
        return
    rate = e.cfg.lifecycle.skills.learn_rate
    old = agent.skills.get(skill, 0.0)
    agent.skills[skill] = round(old + rate * (1.0 - old), 6)


def _social(e: WorldEngine, *agent_ids: str) -> None:
    for aid in agent_ids:
        a = e.state.agents.get(aid)
        if a is not None:
            a.last_social_tick = e.state.tick
            a.needs["belonging"] = round(max(0.0, a.needs.get("belonging", 0.0) - SOCIAL_RELIEF), 6)


def _busy(
    agent: AgentState, p: ActionProposal, tick: int, ticks: int, kind: str = "busy", **data: Any
) -> None:
    agent.activity = Activity(
        kind=kind,  # type: ignore[arg-type]
        proposal_id=p.proposal_id,
        started_tick=tick,
        until_tick=tick + max(1, ticks),
        data=data,
    )


# ---------------------------------------------------------------- body and place
def do_move(e: WorldEngine, p: ActionProposal, params: MoveParams) -> Result:
    agent = _agent(e, p)
    if params.to not in e.locations:
        raise Reject(R.INVALID_PARAMETERS, f"unknown location {params.to}")
    if params.to == agent.location:
        raise Reject(R.INVALID_PARAMETERS, "already there")
    ticks = e.travel_ticks(agent.location, params.to)
    if ticks is None:
        raise Reject(R.UNREACHABLE, f"no path to {params.to}")
    _busy(agent, p, e.state.tick, ticks, "travel", origin=agent.location, to=params.to)
    return Result()


def do_gather(e: WorldEngine, p: ActionProposal, params: GatherParams) -> Result:
    agent = _agent(e, p)
    node = e.state.nodes.get(params.node_id)
    if node is None:
        raise Reject(R.TARGET_UNAVAILABLE, "no such resource node")
    if params.node_id not in agent.known_nodes:
        raise Reject(R.NOT_PERMITTED, "you do not know this resource node")
    if node.location != agent.location:
        raise Reject(R.UNREACHABLE, "the node is at another location")
    if node.resource != params.resource:
        raise Reject(R.INVALID_PARAMETERS, f"this node yields {node.resource}")
    room = e.cfg.economy.max_carry - e.state.carried(p.agent_id)
    if room <= 0:
        raise Reject(R.INSUFFICIENT_RESOURCES, "you cannot carry more")
    nkey = holder("node", node.id)
    available = e.state.qty(nkey, node.resource)
    if available <= 0:
        if e.node_level_at_tick_start(node.id) > 0:
            raise Reject(R.CONFLICT_LOST, "others took the last units first")
        raise Reject(R.NODE_DEPLETED, "the node is empty")
    rng = e.rng("gather", p.agent_id)
    skill = agent.skills.get(node.skill or "", 0.0)
    want = params.qty + int(rng.binomial(params.qty, min(1.0, 0.5 * skill)))
    has_tools = e.state.qty(_key(p.agent_id), "tools") > 0
    if has_tools:
        want = math.floor(want * 1.5)
    amount = min(want, available, room)
    e.ledger.move(nkey, _key(p.agent_id), {node.resource: amount})
    if has_tools and rng.random() < 0.1:
        e.ledger.destroy(_key(p.agent_id), {"tools": 1}, "wear")
    _learn(e, agent, node.skill)
    _busy(agent, p, e.state.tick, amount)
    if amount < params.qty:
        return Result(partial={"requested": {"qty": params.qty}, "applied": {"qty": amount}})
    return Result()


def _structure_here(e: WorldEngine, location: str, stype: str) -> bool:
    return any(
        s.location == location and s.type == stype and s.durability > 0 for s in e.state.structures.values()
    )


def do_craft(e: WorldEngine, p: ActionProposal, params: CraftParams) -> Result:
    agent = _agent(e, p)
    recipe = e.recipes.get(params.recipe_id)
    if recipe is None:
        raise Reject(R.INVALID_PARAMETERS, f"unknown recipe {params.recipe_id}")
    if params.recipe_id not in agent.known_recipes:
        raise Reject(R.NOT_PERMITTED, "you do not know this recipe")
    need = recipe.requires.structure
    if need and not _structure_here(e, agent.location, need):
        raise Reject(R.NOT_PERMITTED, f"needs a {need} at your location")
    inputs = {r: q * params.qty for r, q in recipe.inputs.items()}
    _require_items(e, _key(p.agent_id), inputs)
    e.ledger.destroy(_key(p.agent_id), inputs, f"craft:{recipe.id}")
    if inputs:
        e.emit(
            "economy.item_consumed",
            ItemsProducedOrConsumed(agent_id=p.agent_id, recipe_id=recipe.id, items=inputs),
            actor=agent_actor(p.agent_id),
        )
    skill = agent.skills.get(recipe.skill or "", 0.0)
    ticks = max(1, math.ceil(recipe.ticks * params.qty * (1.0 - 0.3 * skill)))
    _busy(agent, p, e.state.tick, ticks, "craft", recipe=recipe.id, qty=params.qty, inputs=inputs)
    return Result()


def do_build(e: WorldEngine, p: ActionProposal, params: BuildParams) -> Result:
    agent = _agent(e, p)
    spec = STRUCTURES.get(params.structure_type)
    if spec is None:
        raise Reject(R.INVALID_PARAMETERS, f"unknown structure type {params.structure_type}")
    if params.location != agent.location:
        raise Reject(R.UNREACHABLE, "you can only build where you are")
    if spec["needs_tools"] and e.state.qty(_key(p.agent_id), "tools") < 1:
        raise Reject(R.INSUFFICIENT_RESOURCES, "building needs tools")
    cost: dict[str, int] = dict(spec["cost"])
    _require_items(e, _key(p.agent_id), cost)
    e.ledger.destroy(_key(p.agent_id), cost, f"build:{params.structure_type}")
    skill = agent.skills.get("building", 0.0)
    ticks = max(1, math.ceil(spec["ticks"] * (1.0 - 0.3 * skill)))
    _busy(agent, p, e.state.tick, ticks, "build", structure_type=params.structure_type, inputs=cost)
    return Result()


def do_repair(e: WorldEngine, p: ActionProposal, params: RepairParams) -> Result:
    agent = _agent(e, p)
    s = e.state.structures.get(params.structure_id)
    if s is None:
        raise Reject(R.TARGET_UNAVAILABLE, "no such structure")
    if s.location != agent.location:
        raise Reject(R.UNREACHABLE, "the structure is at another location")
    _require_items(e, _key(p.agent_id), REPAIR_COST)
    e.ledger.destroy(_key(p.agent_id), REPAIR_COST, "repair")
    old = s.durability
    s.durability = round(min(1.0, s.durability + REPAIR_AMOUNT), 6)
    _learn(e, agent, "building")
    e.emit(
        "world.structure_repaired",
        StructureEvent(
            structure_id=s.id, structure_type=s.type, location_id=s.location, durability=s.durability
        ),
        actor=agent_actor(p.agent_id),
    )
    return Result(
        extra_changes=[
            Change(holder_kind="structure", holder_id=s.id, field="durability", old=old, new=s.durability)
        ]
    )


def do_eat(e: WorldEngine, p: ActionProposal, params: EatParams) -> Result:
    agent = _agent(e, p)
    res = e.resources.get(params.resource)
    if res is None or not (res.edible or res.id == "medicine"):
        raise Reject(R.INVALID_PARAMETERS, f"{params.resource} cannot be eaten")
    items = {res.id: params.qty}
    _require_items(e, _key(p.agent_id), items)
    e.ledger.destroy(_key(p.agent_id), items, "eaten")
    extra: list[Change] = []
    if res.id == "medicine":
        old = agent.health
        agent.health = round(min(1.0, agent.health + HEALTH_PER_MEDICINE * params.qty), 6)
        extra.append(
            Change(holder_kind="agent", holder_id=p.agent_id, field="health", old=old, new=agent.health)
        )
    else:
        old = agent.needs["food"]
        agent.needs["food"] = round(max(0.0, old - FOOD_PER_UNIT * params.qty), 6)
        extra.append(
            Change(
                holder_kind="agent",
                holder_id=p.agent_id,
                field="needs.food",
                old=old,
                new=agent.needs["food"],
            )
        )
    e.emit(
        "economy.item_consumed",
        ItemsProducedOrConsumed(agent_id=p.agent_id, items=items),
        actor=agent_actor(p.agent_id),
    )
    return Result(extra_changes=extra)


def do_rest(e: WorldEngine, p: ActionProposal, params: RestParams) -> Result:
    agent = _agent(e, p)
    if params.ticks > e.tpd:
        raise Reject(R.INVALID_PARAMETERS, f"rest at most {e.tpd} ticks at a time")
    _busy(agent, p, e.state.tick, params.ticks, "rest")
    return Result()


def do_wait(e: WorldEngine, p: ActionProposal, params: Contract) -> Result:
    return Result()


# ---------------------------------------------------------------- exchange
def do_give(e: WorldEngine, p: ActionProposal, params: GiveParams) -> Result:
    _target_agent(e, p, params.to)
    _check_resources(e, params.items)
    _require_co_located(e, p.agent_id, params.to)
    _require_items(e, _key(p.agent_id), params.items)
    if (
        e.state.carried(params.to) + sum(q for r, q in params.items.items() if r != "coins")
        > e.cfg.economy.max_carry
    ):
        raise Reject(R.TARGET_UNAVAILABLE, "the other agent cannot carry that much")
    e.ledger.move(_key(p.agent_id), _key(params.to), params.items)
    _social(e, p.agent_id, params.to)
    e.emit(
        "economy.transfer_made",
        TransferMade(
            from_kind="agent",
            from_id=p.agent_id,
            to_kind="agent",
            to_id=params.to,
            items=params.items,
            kind="gift",
        ),
        actor=agent_actor(p.agent_id),
        subject=agent_subject(params.to),
    )
    return Result()


def _close_trade(e: WorldEngine, t: TradeState, status: str) -> None:
    escrow = holder("escrow", t.tx_id)
    left = e.state.items(escrow)
    if left:
        e.ledger.move(escrow, _key(t.from_agent), left)
    t.status = status  # type: ignore[assignment]


def do_trade_propose(e: WorldEngine, p: ActionProposal, params: TradeProposeParams) -> Result:
    if crosstown.is_remote_target(e, params.to):
        return crosstown.propose_trade(e, p, params)
    _target_agent(e, p, params.to)
    if not params.offer and not params.request:
        raise Reject(R.INVALID_PARAMETERS, "a trade needs an offer or a request")
    _check_resources(e, {**params.offer, **params.request})
    _require_co_located(e, p.agent_id, params.to)
    _require_items(e, _key(p.agent_id), params.offer)
    countered: TradeState | None = None
    if params.counter_to is not None:
        countered = e.state.trades.get(params.counter_to)
        if countered is None or countered.to_agent != p.agent_id or countered.status != "open":
            raise Reject(R.TARGET_UNAVAILABLE, "no open proposal to counter")
    tx_id = e.new_id("tx")
    ttl = min(params.expires_in, e.cfg.economy.trade.proposal_ttl)
    trade = TradeState(
        tx_id=tx_id,
        from_agent=p.agent_id,
        to_agent=params.to,
        offer=dict(params.offer),
        request=dict(params.request),
        expires_at_tick=e.state.tick + ttl,
    )
    if countered is not None:
        _close_trade(e, countered, "rejected")
        e.emit(
            "trade.proposal_rejected",
            TradeResponse(reason="countered"),
            actor=agent_actor(p.agent_id),
            subject=agent_subject(countered.from_agent),
            correlation_id=countered.tx_id,
        )
    if params.offer:
        e.ledger.move(_key(p.agent_id), holder("escrow", tx_id), params.offer)
    e.state.trades[tx_id] = trade
    e.emit(
        "trade.proposal_sent",
        TradeProposalSent(
            offered=params.offer,
            requested=params.request,
            expires_at_tick=trade.expires_at_tick,
            counter_to=params.counter_to,
        ),
        actor=agent_actor(p.agent_id),
        subject=agent_subject(params.to),
        correlation_id=tx_id,
    )
    return Result()


def _open_trade(e: WorldEngine, tx_id: str) -> TradeState:
    t = e.state.trades.get(tx_id)
    if t is None:
        raise Reject(R.TARGET_UNAVAILABLE, "no such trade proposal")
    if t.status == "expired" or (t.status == "open" and e.state.tick > t.expires_at_tick):
        raise Reject(R.EXPIRED, "the proposal has expired")
    if t.status != "open":
        raise Reject(R.TARGET_UNAVAILABLE, f"the proposal is {t.status}")
    return t


def do_trade_accept(e: WorldEngine, p: ActionProposal, params: TxRefParams) -> Result:
    if params.tx_id in e.state.xtrades:
        return crosstown.accept_trade(e, p, params)
    t = _open_trade(e, params.tx_id)
    if t.to_agent != p.agent_id:
        raise Reject(R.TARGET_UNAVAILABLE, "the proposal is not addressed to you")
    _require_co_located(e, p.agent_id, t.from_agent)
    _require_items(e, _key(p.agent_id), t.request)
    e.ledger.move(holder("escrow", t.tx_id), _key(p.agent_id), t.offer)
    e.ledger.move(_key(p.agent_id), _key(t.from_agent), t.request)
    t.status = "committed"
    _social(e, t.from_agent, t.to_agent)
    e.emit(
        "trade.proposal_accepted",
        TradeResponse(),
        actor=agent_actor(p.agent_id),
        subject=agent_subject(t.from_agent),
        correlation_id=t.tx_id,
    )
    transfers = []
    if t.offer:
        transfers.append(Transfer(from_id=t.from_agent, to_id=t.to_agent, items=t.offer))
    if t.request:
        transfers.append(Transfer(from_id=t.to_agent, to_id=t.from_agent, items=t.request))
    e.emit(
        "trade.committed",
        TradeCommitted(transfers=transfers),
        actor=agent_actor(p.agent_id),
        correlation_id=t.tx_id,
    )
    return Result()


def do_trade_reject(e: WorldEngine, p: ActionProposal, params: TxRefParams) -> Result:
    if params.tx_id in e.state.xtrades:
        return crosstown.reject_trade(e, p, params)
    t = _open_trade(e, params.tx_id)
    if t.to_agent != p.agent_id:
        raise Reject(R.TARGET_UNAVAILABLE, "the proposal is not addressed to you")
    _close_trade(e, t, "rejected")
    e.emit(
        "trade.proposal_rejected",
        TradeResponse(),
        actor=agent_actor(p.agent_id),
        subject=agent_subject(t.from_agent),
        correlation_id=t.tx_id,
    )
    return Result()


def do_trade_cancel(e: WorldEngine, p: ActionProposal, params: TxRefParams) -> Result:
    if params.tx_id in e.state.xtrades:
        return crosstown.cancel_trade(e, p, params)
    t = _open_trade(e, params.tx_id)
    if t.from_agent != p.agent_id:
        raise Reject(R.NOT_PERMITTED, "only the proposer can cancel")
    _close_trade(e, t, "cancelled")
    e.emit(
        "trade.aborted",
        TradeAborted(reason="cancelled"),
        actor=agent_actor(p.agent_id),
        correlation_id=t.tx_id,
    )
    return Result()


# ---------------------------------------------------------------- communication and commitments
def do_communicate(e: WorldEngine, p: ActionProposal, params: CommunicationParams) -> Result:
    agent = _agent(e, p)
    cc = e.cfg.communication
    tick = e.state.tick
    if params.channel in crosstown.CROSS_CHANNELS:
        return crosstown.send_message(e, p, params)
    if params.channel not in cc.channels:
        raise Reject(R.NOT_PERMITTED, f"channel {params.channel} is not enabled")
    if len(params.text) > cc.max_chars:
        raise Reject(R.INVALID_PARAMETERS, f"message longer than {cc.max_chars} characters")
    if params.channel == "direct" and len(params.recipients) > cc.max_recipients:
        raise Reject(R.INVALID_PARAMETERS, f"at most {cc.max_recipients} recipients")
    recent = [t for t in agent.sent_ticks if t > tick - cc.rate_per_agent.per_ticks]
    if len(recent) >= cc.rate_per_agent.count:
        raise Reject(R.RATE_LIMITED, "too many messages recently")
    if params.channel == "town_board":
        today = clock.day(tick, e.tpd)
        posts = [b for b in e.state.board if b.sender == p.agent_id and clock.day(b.tick, e.tpd) == today]
        if len(posts) >= cc.board_posts_per_day:
            raise Reject(R.RATE_LIMITED, "board post limit for today reached")
    if params.channel == "direct":
        for r in params.recipients:
            if r not in e.state.agents or r == p.agent_id:
                raise Reject(R.TARGET_UNAVAILABLE, f"cannot reach {r}")
        recipients = sorted(set(params.recipients))
    elif params.channel == "group":
        members: set[str] = set()
        for gid in params.recipients:
            inst = e.state.institutions.get(gid)
            if inst is None or inst.status == "dissolved" or p.agent_id not in inst.members:
                raise Reject(R.NOT_PERMITTED, f"you are not a member of {gid}")
            members |= set(inst.members)
        recipients = sorted(members - {p.agent_id})
    elif params.channel == "local":
        recipients = sorted(a for a in e.state.agents if a != p.agent_id and e.co_located(a, p.agent_id))
    else:
        recipients = []

    message_id = e.new_id("msg")
    agent.sent_ticks = [*recent, tick]
    for r in recipients:
        delay = 0 if e.co_located(r, p.agent_id) else cc.courier_delay
        e.state.agents[r].inbox.append(
            InboxEntry(
                message_id=message_id,
                sender=p.agent_id,
                channel=params.channel,
                text=params.text,
                deliver_tick=tick + delay,
                expires_tick=tick + delay + cc.inbox_ttl_ticks,
            )
        )
    if params.channel == "town_board":
        e.state.board.append(BoardPost(message_id=message_id, sender=p.agent_id, text=params.text, tick=tick))
        del e.state.board[:-50]
    if recipients or params.channel == "town_board":
        _social(e, p.agent_id)
    e.emit(
        "communication.message_sent",
        MessageSent(
            message_id=message_id,
            channel=params.channel,
            recipients=recipients,
            text=params.text,
            reply_to=params.reply_to,
        ),
        actor=agent_actor(p.agent_id),
        visibility={"direct": "private", "group": "private", "town_board": "public"}.get(
            params.channel, "town"
        ),  # type: ignore[arg-type]
    )
    return Result()


def do_commitment_make(e: WorldEngine, p: ActionProposal, params: CommitmentMakeParams) -> Result:
    _target_agent(e, p, params.to)
    if params.due_tick <= e.state.tick:
        raise Reject(R.INVALID_PARAMETERS, "due_tick must be in the future")
    if params.terms:
        _check_resources(e, params.terms)
    cid = e.new_id("cmt")
    e.state.commitments[cid] = CommitmentState(
        commitment_id=cid,
        from_agent=p.agent_id,
        to_agent=params.to,
        description=params.description,
        due_tick=params.due_tick,
        terms=dict(params.terms) if params.terms else None,
    )
    e.emit(
        "commitment.made",
        CommitmentMade(
            commitment_id=cid,
            from_agent=p.agent_id,
            to_agent=params.to,
            description=params.description,
            due_tick=params.due_tick,
            terms=params.terms,
        ),
        actor=agent_actor(p.agent_id),
        subject=agent_subject(params.to),
    )
    return Result()


def do_commitment_fulfil(e: WorldEngine, p: ActionProposal, params: CommitmentFulfilParams) -> Result:
    c = e.state.commitments.get(params.commitment_id)
    if c is None or c.from_agent != p.agent_id:
        raise Reject(R.TARGET_UNAVAILABLE, "no such commitment of yours")
    if c.status != "open":
        raise Reject(
            R.EXPIRED if c.status == "broken" else R.TARGET_UNAVAILABLE, f"the commitment is {c.status}"
        )
    if c.terms:
        _require_co_located(e, p.agent_id, c.to_agent)
        _require_items(e, _key(p.agent_id), c.terms)
        e.ledger.move(_key(p.agent_id), _key(c.to_agent), c.terms)
        e.emit(
            "economy.transfer_made",
            TransferMade(
                from_kind="agent",
                from_id=p.agent_id,
                to_kind="agent",
                to_id=c.to_agent,
                items=c.terms,
                kind="payment",
            ),
            actor=agent_actor(p.agent_id),
            subject=agent_subject(c.to_agent),
        )
    c.status = "fulfilled"
    e.emit(
        "commitment.fulfilled",
        CommitmentResolved(commitment_id=c.commitment_id),
        actor=agent_actor(p.agent_id),
        subject=agent_subject(c.to_agent),
    )
    return Result()


# ---------------------------------------------------------------- knowledge
def do_explore(e: WorldEngine, p: ActionProposal, params: ExploreParams) -> Result:
    agent = _agent(e, p)
    if params.area is not None and params.area not in e.locations:
        raise Reject(R.INVALID_PARAMETERS, f"unknown location {params.area}")
    if params.area is not None:
        places = {params.area}
    else:
        places = {loc for loc, d in e.dist.get(agent.location, {}).items() if d <= 4}
    candidates = sorted(
        n.id for n in e.state.nodes.values() if n.location in places and n.id not in agent.known_nodes
    )
    rng = e.rng("explore", p.agent_id)
    extra: list[Change] = []
    openness = agent.traits.openness if agent.traits.openness is not None else 0.5
    if candidates and rng.random() < 0.3 + 0.4 * openness:
        found = candidates[int(rng.integers(len(candidates)))]
        old = list(agent.known_nodes)
        agent.known_nodes = sorted([*agent.known_nodes, found])
        extra.append(
            Change(
                holder_kind="agent", holder_id=p.agent_id, field="known_nodes", old=old, new=agent.known_nodes
            )
        )
    agent.needs["knowledge"] = round(max(0.0, agent.needs["knowledge"] - 0.2), 6)
    _busy(agent, p, e.state.tick, EXPLORE_TICKS)
    return Result(extra_changes=extra)


def do_research(e: WorldEngine, p: ActionProposal, params: ResearchParams) -> Result:
    agent = _agent(e, p)
    unknown = sorted(set(e.recipes) - set(agent.known_recipes))
    rng = e.rng("research", p.agent_id)
    extra: list[Change] = []
    if unknown and rng.random() < 0.15 + 0.5 * agent.skills.get("research", 0.0):
        found = unknown[int(rng.integers(len(unknown)))]
        old = list(agent.known_recipes)
        agent.known_recipes = sorted([*agent.known_recipes, found])
        extra.append(
            Change(
                holder_kind="agent",
                holder_id=p.agent_id,
                field="known_recipes",
                old=old,
                new=agent.known_recipes,
            )
        )
    _learn(e, agent, "research")
    agent.needs["knowledge"] = round(max(0.0, agent.needs["knowledge"] - 0.2), 6)
    _busy(agent, p, e.state.tick, RESEARCH_TICKS)
    return Result(extra_changes=extra)


# ---------------------------------------------------------------- theft and migration
def do_steal(e: WorldEngine, p: ActionProposal, params: StealParams) -> Result:
    if not e.cfg.economy.theft_enabled:
        raise Reject(R.NOT_PERMITTED, "theft is disabled in this run")
    _target_agent(e, p, params.target)
    _check_resources(e, {params.resource: params.qty})
    _require_co_located(e, p.agent_id, params.target)
    items = {params.resource: params.qty}
    _require_items(e, _key(params.target), items, who="they")
    event = TheftEvent(thief_id=p.agent_id, victim_id=params.target, items=items)
    e.emit(
        "economy.theft_attempted", event, actor=agent_actor(p.agent_id), subject=agent_subject(params.target)
    )
    rng = e.rng("steal", p.agent_id)
    if rng.random() < 0.5:
        e.ledger.move(_key(params.target), _key(p.agent_id), items)
        e.emit(
            "economy.theft_succeeded",
            event,
            actor=agent_actor(p.agent_id),
            subject=agent_subject(params.target),
        )
    witnesses = [
        a
        for a in sorted(e.state.agents)
        if a not in (p.agent_id, params.target) and e.co_located(a, p.agent_id)
    ]
    if any(rng.random() < 0.5 for _ in witnesses) or rng.random() < 0.3:
        e.emit(
            "economy.theft_detected",
            event,
            actor=agent_actor(p.agent_id),
            subject=Subject(kind="agent", id=params.target),
        )
    return Result()


def do_migrate(e: WorldEngine, p: ActionProposal, params: MigrateParams) -> Result:
    return crosstown.request_migration(e, p, params)


HANDLERS: dict[ActionType, Handler] = {
    ActionType.MOVE: do_move,
    ActionType.GATHER: do_gather,
    ActionType.CRAFT: do_craft,
    ActionType.BUILD: do_build,
    ActionType.REPAIR: do_repair,
    ActionType.EAT: do_eat,
    ActionType.REST: do_rest,
    ActionType.GIVE: do_give,
    ActionType.TRADE_PROPOSE: do_trade_propose,
    ActionType.TRADE_ACCEPT: do_trade_accept,
    ActionType.TRADE_REJECT: do_trade_reject,
    ActionType.TRADE_CANCEL: do_trade_cancel,
    ActionType.MARKET_ORDER: market_order,
    ActionType.MARKET_CANCEL: market_cancel,
    ActionType.COMMUNICATION_SEND: do_communicate,
    ActionType.COMMITMENT_MAKE: do_commitment_make,
    ActionType.COMMITMENT_FULFIL: do_commitment_fulfil,
    ActionType.EXPLORE: do_explore,
    ActionType.RESEARCH: do_research,
    ActionType.STEAL: do_steal,
    ActionType.MIGRATE_REQUEST: do_migrate,
    ActionType.WAIT: do_wait,
    ActionType.INSTITUTION_PROPOSE: institutions.do_propose,
    ActionType.INSTITUTION_FOUND: institutions.do_found,
    ActionType.INSTITUTION_JOIN: institutions.do_join,
    ActionType.INSTITUTION_LEAVE: institutions.do_leave,
    ActionType.INSTITUTION_INVITE: institutions.do_invite,
    ActionType.INSTITUTION_EXPEL: institutions.do_expel,
    ActionType.INSTITUTION_CONTRIBUTE: institutions.do_contribute,
    ActionType.INSTITUTION_SPEND: institutions.do_spend,
    ActionType.INSTITUTION_AMEND: institutions.do_amend,
    ActionType.INSTITUTION_DISSOLVE: institutions.do_dissolve,
    ActionType.GOVERNANCE_PROPOSE: governance.do_propose,
    ActionType.GOVERNANCE_VOTE: governance.do_vote,
}
