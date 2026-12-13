"""Market order book: continuous double auction, price-time priority (README_ECONOMY §7).

Limit orders reserve what they may need (items for sells, ``qty * price`` coins for buys) in a
``market:<order_id>`` holding. A match trades at the resting order's price; a buyer whose
limit was higher gets the difference back.
"""

from __future__ import annotations

from mas.contracts.actions import ActionProposal, MarketCancelParams, MarketOrderParams, RejectionReason
from mas.contracts.events.catalogue import OrderClosed, OrderFilled, OrderPlaced
from mas.contracts.events.emitted import agent_actor, agent_subject
from mas.world.engine import Reject, Result, WorldEngine
from mas.world.state import OrderState, holder

R = RejectionReason


def _release(e: WorldEngine, order: OrderState) -> None:
    key = holder("market", order.order_id)
    left = e.state.items(key)
    if left:
        e.ledger.move(key, holder("agent", order.agent_id), left)
    e.state.orders.pop(order.order_id, None)


def market_order(e: WorldEngine, p: ActionProposal, params: MarketOrderParams) -> Result:
    if not e.cfg.economy.market.enabled:
        raise Reject(R.NOT_PERMITTED, "there is no market in this run")
    if not e.cfg.economy.currency_enabled:
        raise Reject(R.NOT_PERMITTED, "markets need currency; this run has none")
    if params.resource not in e.resources or params.resource == "coins":
        raise Reject(R.INVALID_PARAMETERS, f"{params.resource} cannot be traded on the market")
    agent = e.state.agents[p.agent_id]
    market_id = params.market_id or agent.location
    if market_id not in e.markets:
        raise Reject(R.UNREACHABLE, "you are not at a market")
    if agent.location != market_id:
        raise Reject(R.UNREACHABLE, "you must be at the market to place orders")
    me = holder("agent", p.agent_id)
    reserve = {params.resource: params.qty} if params.side == "sell" else {"coins": params.qty * params.price}
    if not e.ledger.has(me, reserve):
        raise Reject(R.INSUFFICIENT_RESOURCES, "not enough to cover the order")

    e.state.order_seq += 1
    order = OrderState(
        order_id=e.new_id("ord"),
        market_id=market_id,
        agent_id=p.agent_id,
        side=params.side,
        resource=params.resource,
        qty=params.qty,
        price=params.price,
        placed_tick=e.state.tick,
        seq=e.state.order_seq,
    )
    e.ledger.move(me, holder("market", order.order_id), reserve)
    e.state.orders[order.order_id] = order
    e.emit(
        "economy.order_placed",
        OrderPlaced(
            order_id=order.order_id,
            market_id=market_id,
            agent_id=p.agent_id,
            side=params.side,
            resource=params.resource,
            qty=params.qty,
            price=params.price,
        ),
        actor=agent_actor(p.agent_id),
        visibility="public",
    )
    match(e, order)
    return Result()


def match(e: WorldEngine, incoming: OrderState) -> None:
    """Fill ``incoming`` against resting orders on the other side, best price first, then oldest."""
    other = "sell" if incoming.side == "buy" else "buy"
    book = [
        o
        for o in e.state.orders.values()
        if o.market_id == incoming.market_id
        and o.resource == incoming.resource
        and o.side == other
        and o.order_id != incoming.order_id
    ]
    if incoming.side == "buy":
        book = sorted((o for o in book if o.price <= incoming.price), key=lambda o: (o.price, o.seq))
    else:
        book = sorted((o for o in book if o.price >= incoming.price), key=lambda o: (-o.price, o.seq))
    for resting in book:
        if incoming.qty == 0:
            break
        qty = min(incoming.qty, resting.qty)
        price = resting.price
        buy, sell = (incoming, resting) if incoming.side == "buy" else (resting, incoming)
        e.ledger.move(holder("market", sell.order_id), holder("agent", buy.agent_id), {sell.resource: qty})
        e.ledger.move(holder("market", buy.order_id), holder("agent", sell.agent_id), {"coins": qty * price})
        if buy.price > price:
            e.ledger.move(
                holder("market", buy.order_id),
                holder("agent", buy.agent_id),
                {"coins": qty * (buy.price - price)},
            )
        incoming.qty -= qty
        resting.qty -= qty
        e.state.last_prices.setdefault(incoming.market_id, {})[incoming.resource] = price
        e.emit(
            "economy.order_filled",
            OrderFilled(order_id=incoming.order_id, counter_order_id=resting.order_id, qty=qty, price=price),
            actor=agent_actor(incoming.agent_id),
            subject=agent_subject(resting.agent_id),
            visibility="public",
        )
        if resting.qty == 0:
            _release(e, resting)
    if incoming.qty == 0:
        _release(e, incoming)


def market_cancel(e: WorldEngine, p: ActionProposal, params: MarketCancelParams) -> Result:
    order = e.state.orders.get(params.order_id)
    if order is None or order.agent_id != p.agent_id:
        raise Reject(R.TARGET_UNAVAILABLE, "no such open order of yours")
    remaining = order.qty
    _release(e, order)
    e.emit(
        "economy.order_cancelled",
        OrderClosed(order_id=order.order_id, remaining_qty=remaining),
        actor=agent_actor(p.agent_id),
        visibility="public",
    )
    return Result()


def expire_orders(e: WorldEngine) -> None:
    ttl = e.cfg.economy.market.order_ttl
    for order in sorted(e.state.orders.values(), key=lambda o: o.seq):
        if e.state.tick - order.placed_tick >= ttl:
            remaining = order.qty
            _release(e, order)
            e.emit(
                "economy.order_expired",
                OrderClosed(order_id=order.order_id, remaining_qty=remaining),
                visibility="public",
            )
    e.ledger.take_changes()


def best_quotes(e: WorldEngine, market_id: str, resource: str) -> tuple[int | None, int | None]:
    bids = [
        o.price
        for o in e.state.orders.values()
        if o.market_id == market_id and o.resource == resource and o.side == "buy"
    ]
    asks = [
        o.price
        for o in e.state.orders.values()
        if o.market_id == market_id and o.resource == resource and o.side == "sell"
    ]
    return (max(bids) if bids else None, min(asks) if asks else None)
