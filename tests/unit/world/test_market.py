"""Order book matching against hand-computed books (README_ECONOMY §7, §14)."""

from __future__ import annotations

from mas.contracts.actions import RejectionReason
from mas.world import invariants
from tests.helpers import A1, A2, A3, act, grant, make_engine, result, types

A4 = "agent-town-a-004"


def _at_market(e, *agents):
    for a in agents:
        e.state.agents[a].location = "loc-market"


def test_price_time_priority_and_refund():
    e = make_engine()
    _at_market(e, A1, A2, A3)
    grant(e, A1, {"food": 3})
    grant(e, A2, {"food": 2})
    grant(e, A3, {"coins": 20})
    act(e, A1, "market.order", side="sell", resource="food", qty=3, price=2)
    act(e, A2, "market.order", side="sell", resource="food", qty=2, price=3)
    out = act(e, A3, "market.order", side="buy", resource="food", qty=4, price=3)
    fills = [(em.payload.qty, em.payload.price) for em in out if em.event_type == "economy.order_filled"]
    assert fills == [(3, 2), (1, 3)]  # cheapest first, each at the resting price
    assert e.state.qty("agent:" + A3, "food") == 4
    assert e.state.qty("agent:" + A3, "coins") == 20 - (3 * 2 + 1 * 3)  # 3 coins refunded
    assert e.state.qty("agent:" + A1, "coins") == 6
    assert e.state.qty("agent:" + A2, "coins") == 3
    resting = list(e.state.orders.values())
    assert [(o.agent_id, o.side, o.qty, o.price) for o in resting] == [(A2, "sell", 1, 3)]
    assert e.state.last_prices["loc-market"]["food"] == 3
    assert invariants.check(e.state, e.cfg) == []


def test_equal_prices_fill_oldest_first_and_sell_into_best_bid():
    e = make_engine()
    _at_market(e, A1, A2, A3)
    grant(e, A1, {"coins": 10})
    grant(e, A2, {"coins": 10})
    grant(e, A3, {"wood": 3})
    act(e, A1, "market.order", side="buy", resource="wood", qty=2, price=2)
    act(e, A2, "market.order", side="buy", resource="wood", qty=2, price=2)
    out = act(e, A3, "market.order", side="sell", resource="wood", qty=3, price=1)
    fills = [(em.subject.id, em.payload.qty) for em in out if em.event_type == "economy.order_filled"]
    assert fills == [(A1, 2), (A2, 1)]
    assert e.state.qty("agent:" + A3, "coins") == 6  # sold at the resting bid of 2


def test_no_cross_no_fill_then_cancel_and_expiry():
    e = make_engine()
    _at_market(e, A1, A2)
    grant(e, A1, {"food": 2})
    grant(e, A2, {"coins": 5})
    act(e, A1, "market.order", side="sell", resource="food", qty=2, price=4)
    out = act(e, A2, "market.order", side="buy", resource="food", qty=1, price=3)
    assert "economy.order_filled" not in types(out)
    assert e.state.qty("agent:" + A2, "coins") == 2  # 3 reserved
    buy = next(o for o in e.state.orders.values() if o.side == "buy")
    assert "economy.order_cancelled" in types(act(e, A2, "market.cancel", order_id=buy.order_id))
    assert e.state.qty("agent:" + A2, "coins") == 5
    events = e.advance(e.state.tick + e.cfg.economy.market.order_ttl)
    assert "economy.order_expired" in types(events)
    assert e.state.qty("agent:" + A1, "food") == 2 and not e.state.orders
    assert invariants.check(e.state, e.cfg) == []


def test_market_rejections():
    e = make_engine()
    grant(e, A1, {"coins": 1})
    assert result(act(e, A1, "market.order", side="buy", resource="food", qty=1, price=1))[1] == (
        RejectionReason.UNREACHABLE
    )
    _at_market(e, A1)
    assert result(act(e, A1, "market.order", side="buy", resource="food", qty=2, price=1))[1] == (
        RejectionReason.INSUFFICIENT_RESOURCES
    )
    assert result(act(e, A1, "market.order", side="buy", resource="coins", qty=1, price=1))[1] == (
        RejectionReason.INVALID_PARAMETERS
    )
    e2 = make_engine(**{"economy.currency_enabled": False})
    _at_market(e2, A4)
    assert result(act(e2, A4, "market.order", side="sell", resource="food", qty=1, price=1))[1] == (
        RejectionReason.NOT_PERMITTED
    )
