"""Random proposal streams never break the world invariants (README_WORLD_ENGINE §8, §11).

Proposals are drawn against the current state (real node, trade and order IDs mixed with
nonsense) so that both accepted and rejected paths are exercised.
"""

from __future__ import annotations

from typing import Any

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from mas.world import invariants
from tests.helpers import grant, make_engine, proposal

AGENTS = [f"agent-town-a-{i:03d}" for i in range(1, 5)]
RESOURCES = ["food", "wood", "stone", "herbs", "tools", "medicine", "coins"]
FAKE_TX = "tx-01JF3ZQ8K7N2FW9P3GXAQ4HYBR"


def _params(data: st.DataObject, e: Any, agent: str) -> tuple[str, dict[str, Any]]:
    draw = data.draw
    locations = sorted(e.locations)
    nodes = sorted(e.state.nodes)
    others = [a for a in AGENTS if a != agent]
    qty = draw(st.integers(1, 6))
    res = draw(st.sampled_from(RESOURCES))
    trades = sorted(e.state.trades) or [FAKE_TX]
    orders = sorted(e.state.orders) or ["ord-01JF3ZQ8K7N2FW9P3GXAQ4HYBR"]
    action = draw(
        st.sampled_from(
            [
                "move",
                "gather",
                "craft",
                "build",
                "eat",
                "rest",
                "give",
                "trade.propose",
                "trade.accept",
                "trade.reject",
                "trade.cancel",
                "market.order",
                "market.cancel",
                "communication.send",
                "commitment.make",
                "explore",
                "research",
                "steal",
                "wait",
            ]
        )
    )
    p: dict[str, Any]
    if action == "move":
        p = {"to": draw(st.sampled_from(locations))}
    elif action == "gather":
        nid = draw(st.sampled_from(nodes))
        p = {
            "node_id": nid,
            "resource": draw(st.sampled_from([e.state.nodes[nid].resource, res])),
            "qty": qty,
        }
    elif action == "craft":
        p = {"recipe_id": draw(st.sampled_from(sorted(e.recipes))), "qty": draw(st.integers(1, 2))}
    elif action == "build":
        p = {
            "structure_type": draw(st.sampled_from(["house", "workshop", "oven", "castle"])),
            "location": e.state.agents[agent].location,
        }
    elif action == "eat":
        p = {"resource": res, "qty": qty}
    elif action == "rest":
        p = {"ticks": draw(st.integers(1, 4))}
    elif action == "give":
        p = {"to": draw(st.sampled_from(others)), "items": {res: qty}}
    elif action == "trade.propose":
        p = {
            "to": draw(st.sampled_from(others)),
            "offer": {res: qty},
            "request": {draw(st.sampled_from(RESOURCES)): draw(st.integers(1, 3))},
            "expires_in": draw(st.integers(1, 5)),
        }
    elif action in ("trade.accept", "trade.reject", "trade.cancel"):
        p = {"tx_id": draw(st.sampled_from(trades))}
    elif action == "market.order":
        p = {
            "side": draw(st.sampled_from(["buy", "sell"])),
            "resource": res,
            "qty": qty,
            "price": draw(st.integers(1, 5)),
        }
    elif action == "market.cancel":
        p = {"order_id": draw(st.sampled_from(orders))}
    elif action == "communication.send":
        p = {"channel": draw(st.sampled_from(["local", "town_board"])), "text": "hello"}
    elif action == "commitment.make":
        p = {
            "to": draw(st.sampled_from(others)),
            "description": "help",
            "due_tick": e.state.tick + qty,
            "terms": {res: 1},
        }
    elif action == "research":
        p = {"topic": "anything"}
    elif action == "steal":
        p = {"target": draw(st.sampled_from(others)), "resource": res, "qty": qty}
    else:
        p = {}
    return action, p


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(data=st.data(), theft=st.booleans(), seed=st.integers(0, 10_000))
def test_random_proposal_streams_keep_invariants(data: st.DataObject, theft: bool, seed: int) -> None:
    e = make_engine(seed=seed, **{"economy.theft_enabled": theft})
    for i, a in enumerate(AGENTS):
        e.state.agents[a].location = ["loc-square", "loc-market", "loc-orchard", "loc-forest-north"][i]
        grant(e, a, {"food": 5, "wood": 12, "stone": 6, "herbs": 3, "tools": 1, "coins": 20})
    for t in range(1, data.draw(st.integers(5, 25)) + 1):
        e.advance(t)
        props = []
        for a in AGENTS:
            if data.draw(st.booleans()):
                action, params = _params(data, e, a)
                props.append(proposal(e, a, action, **params))
        e.resolve(props, t)
        problems = invariants.check(e.state, e.cfg)
        assert problems == [], (t, problems)
