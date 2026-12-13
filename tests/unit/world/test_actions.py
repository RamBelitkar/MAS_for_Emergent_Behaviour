"""World Engine actions and rejection codes (README_WORLD_ENGINE §3, §4, §11)."""

from __future__ import annotations

from mas.contracts.actions import RejectionReason
from mas.world import invariants
from mas.world.state import StructureState, WorldRule
from tests.helpers import A1, A2, A3, act, free, grant, make_engine, proposal, result, types

SID = "struct-01JF3ZQ8K7N2FW9P3GXAQ4HYBR"


def test_move_takes_path_length_and_arrives():
    e = make_engine()
    e.state.tick = 5  # midday-free check below uses daytime
    e.state.tick = 10
    assert result(act(e, A1, "move", to="loc-quarry")) == ("accepted", None)
    a = e.state.agents[A1]
    assert a.location == "loc-square" and a.activity is not None  # location changes on arrival
    travel = a.activity.until_tick - 10
    assert travel == 6  # square -> forest (4) -> quarry (2)
    events = []
    for t in range(11, 10 + travel + 1):
        events += e.advance(t)
    assert a.location == "loc-quarry" and a.activity is None
    assert "world.agent_moved" in types(events)


def test_gather_moves_units_from_node_and_partial_when_short():
    e = make_engine()
    e.state.agents[A1].location = "loc-quarry"
    node_key = "node:node-quarry-1"
    level = e.state.qty(node_key, "stone")
    assert result(act(e, A1, "gather", node_id="node-quarry-1", resource="stone", qty=2))[0] == "accepted"
    assert e.state.qty("agent:" + A1, "stone") == 2
    assert e.state.qty(node_key, "stone") == level - 2
    free(e, A1)
    e.ledger.destroy(node_key, {"stone": e.state.qty(node_key, "stone") - 1}, "test")
    e.ledger.take_changes()
    e.state.tick += 1
    kind, _ = result(act(e, A1, "gather", node_id="node-quarry-1", resource="stone", qty=3))
    assert kind == "partial"
    assert invariants.check(e.state, e.cfg) == []


def test_craft_consumes_inputs_and_produces_on_completion():
    e = make_engine()
    e.state.agents[A1].location = "loc-forest-north"
    grant(e, A1, {"herbs": 3})
    assert result(act(e, A1, "craft", recipe_id="medicine", qty=1))[0] == "accepted"
    assert e.state.qty("agent:" + A1, "herbs") == 0
    until = e.state.agents[A1].activity.until_tick
    events = []
    for t in range(e.state.tick + 1, until + 1):
        events += e.advance(t)
    assert e.state.qty("agent:" + A1, "medicine") == 1
    assert "economy.item_produced" in types(events)


def test_craft_needs_structure_and_incapacity_refunds_inputs():
    e = make_engine()
    grant(e, A1, {"wood": 2, "stone": 1})
    assert result(act(e, A1, "craft", recipe_id="tools")) == ("rejected", RejectionReason.NOT_PERMITTED)
    e.state.structures[SID] = StructureState(
        id=SID, type="workshop", location="loc-square", owner=A2, built_tick=0
    )
    assert result(act(e, A1, "craft", recipe_id="tools"))[0] == "accepted"
    assert e.state.qty("agent:" + A1, "wood") == 0
    e.fail_activity(A1, "incapacitated")
    out = e.take()
    assert "world.action_failed" in types(out)
    assert e.state.qty("agent:" + A1, "wood") == 2 and e.state.qty("agent:" + A1, "stone") == 1
    assert invariants.check(e.state, e.cfg) == []


def test_build_workshop_without_tools_house_needs_tools():
    e = make_engine()
    e.state.agents[A1].location = "loc-workshops"
    grant(e, A1, {"wood": 20, "stone": 10})
    assert result(act(e, A1, "build", structure_type="workshop", location="loc-workshops"))[0] == "accepted"
    until = e.state.agents[A1].activity.until_tick
    events = []
    for t in range(e.state.tick + 1, until + 1):
        events += e.advance(t)
    assert "world.structure_built" in types(events)
    assert [s.type for s in e.state.structures.values()] == ["workshop"]
    e.state.agents[A1].location = "loc-homes-east"
    kind, reason = result(act(e, A1, "build", structure_type="house", location="loc-homes-east"))
    assert (kind, reason) == ("rejected", RejectionReason.INSUFFICIENT_RESOURCES)


def test_repair_raises_durability():
    e = make_engine()
    e.state.structures[SID] = StructureState(
        id=SID, type="house", location="loc-square", owner=A1, built_tick=0, durability=0.5
    )
    grant(e, A1, {"wood": 2})
    out = act(e, A1, "repair", structure_id=SID)
    assert result(out)[0] == "accepted" and "world.structure_repaired" in types(out)
    assert e.state.structures[SID].durability == 0.8


def test_eat_reduces_hunger_and_medicine_restores_health():
    e = make_engine()
    a = e.state.agents[A1]
    a.needs["food"] = 0.9
    a.health = 0.4
    grant(e, A1, {"food": 2, "medicine": 1})
    act(e, A1, "eat", resource="food", qty=2)
    assert a.needs["food"] == 0.4
    act(e, A1, "eat", resource="medicine", qty=1)
    assert a.health == 0.7
    assert result(act(e, A1, "eat", resource="wood")) == ("rejected", RejectionReason.INVALID_PARAMETERS)


def test_rest_restores_energy():
    e = make_engine()
    a = e.state.agents[A1]
    a.energy = 0.3
    act(e, A1, "rest", ticks=5)
    for t in range(e.state.tick + 1, e.state.tick + 6):
        e.advance(t)
    assert a.energy > 0.5 and a.activity is None


def test_give_and_trade_lifecycle():
    e = make_engine()
    grant(e, A1, {"wood": 5})
    grant(e, A2, {"food": 5})
    out = act(e, A1, "give", to=A2, items={"wood": 1})
    assert result(out)[0] == "accepted" and "economy.transfer_made" in types(out)

    out = act(e, A1, "trade.propose", to=A2, offer={"wood": 2}, request={"food": 3})
    tx = next(em.correlation_id for em in out if em.event_type == "trade.proposal_sent")
    assert e.state.qty(f"escrow:{tx}", "wood") == 2  # offered items are reserved
    out = act(e, A2, "trade.accept", tx_id=tx)
    assert "trade.committed" in types(out)
    assert e.state.qty("agent:" + A1, "food") == 3 and e.state.qty("agent:" + A2, "wood") == 3
    assert invariants.check(e.state, e.cfg) == []


def test_trade_reject_cancel_and_expiry_release_escrow():
    e = make_engine()
    grant(e, A1, {"wood": 6})
    tx1 = act(e, A1, "trade.propose", to=A2, offer={"wood": 2}, request={"food": 1})[-1].correlation_id
    tx2 = act(e, A1, "trade.propose", to=A2, offer={"wood": 2}, request={"food": 1})[-1].correlation_id
    tx3 = act(e, A1, "trade.propose", to=A2, offer={"wood": 2}, request={"food": 1}, expires_in=2)[
        -1
    ].correlation_id
    assert e.state.qty("agent:" + A1, "wood") == 0
    assert "trade.proposal_rejected" in types(act(e, A2, "trade.reject", tx_id=tx1))
    assert "trade.aborted" in types(act(e, A1, "trade.cancel", tx_id=tx2))
    expiry = e.state.trades[tx3].expires_at_tick
    events = []
    for t in range(e.state.tick + 1, expiry + 2):
        events += e.advance(t)
    assert "trade.proposal_expired" in types(events)
    assert e.state.qty("agent:" + A1, "wood") == 6
    assert invariants.check(e.state, e.cfg) == []


def test_messages_are_delivered_read_and_rate_limited():
    e = make_engine()
    e.state.agents[A3].location = "loc-market"
    out = act(e, A1, "communication.send", channel="local", text="Good day.")
    sent = next(em for em in out if em.event_type == "communication.message_sent")
    assert set(sent.payload.recipients) == {A2, "agent-town-a-004"}  # A3 is elsewhere
    act(e, A1, "communication.send", channel="direct", recipients=[A3], text="Hello")
    delivered = e.advance(e.state.tick + 1)
    assert sum(em.event_type == "communication.message_delivered" for em in delivered) == 2
    obs = e.observe(A2)
    assert obs.inbox and obs.inbox[0].text == "Good day."
    assert "communication.message_read" in types(e.consume_observation(A2, obs))
    assert e.state.agents[A2].inbox == []
    # A3 gets the direct message after the courier delay
    for t in range(e.state.tick + 1, e.state.tick + e.cfg.communication.courier_delay + 1):
        e.advance(t)
    assert e.observe(A3).inbox[0].text == "Hello"


def test_commitment_made_fulfilled_and_broken():
    e = make_engine()
    grant(e, A1, {"wood": 1})
    out = act(
        e,
        A1,
        "commitment.make",
        to=A2,
        description="bring wood",
        due_tick=e.state.tick + 5,
        terms={"wood": 1},
    )
    cid = next(em.payload.commitment_id for em in out if em.event_type == "commitment.made")
    assert "commitment.fulfilled" in types(act(e, A1, "commitment.fulfil", commitment_id=cid))
    assert e.state.qty("agent:" + A2, "wood") == 1
    out = act(e, A1, "commitment.make", to=A2, description="visit", due_tick=e.state.tick + 2)
    events = []
    for t in range(e.state.tick + 1, e.state.tick + 4):
        events += e.advance(t)
    assert "commitment.broken" in types(events)


def test_explore_and_research_change_knowledge_only():
    e = make_engine()
    a = e.state.agents[A1]
    a.known_nodes = []
    a.known_recipes = []
    a.traits = a.traits.model_copy(update={"openness": 1.0})
    a.skills["research"] = 1.0
    found_node = found_recipe = False
    for i in range(20):
        free(e, A1)
        e.state.tick += 1
        act(e, A1, "explore")
        free(e, A1)
        act(e, A1, "research", topic=f"topic {i}")
        found_node |= bool(a.known_nodes)
        found_recipe |= bool(a.known_recipes)
    assert found_node and found_recipe
    assert invariants.check(e.state, e.cfg) == []


def test_steal_only_when_enabled():
    e = make_engine()
    grant(e, A2, {"food": 3})
    assert result(act(e, A1, "steal", target=A2, resource="food", qty=1)) == (
        "rejected",
        RejectionReason.NOT_PERMITTED,
    )
    e = make_engine(**{"economy.theft_enabled": True})
    grant(e, A2, {"food": 3})
    outcomes = []
    for _ in range(10):
        e.state.tick += 1
        outcomes += types(act(e, A1, "steal", target=A2, resource="food", qty=1))
    assert "economy.theft_attempted" in outcomes and "economy.theft_succeeded" in outcomes
    assert invariants.check(e.state, e.cfg) == []


# ---------------------------------------------------------------- every rejection code (§11)
def _reason(events):
    kind, reason = result(events)
    assert kind == "rejected", events
    return reason


def test_every_rejection_code_is_reachable():
    e = make_engine()
    seen: set[str] = set()

    def raw(**fields):
        return e.resolve([fields], e.state.tick)

    seen.add(_reason(raw(proposal_id="prop-x", agent_id=A1, action_type="fly", parameters={})))
    seen.add(_reason(raw(proposal_id="prop-x", agent_id=A1, action_type="move", parameters={})))
    act(e, A3, "institution.propose", name="Crew", kind="club", purpose="meet")
    forming = next(iter(e.state.institutions))
    seen.add(_reason(act(e, A1, "institution.join", institution_id=forming)))  # not invited: not_permitted
    seen.add(_reason(act(e, A1, "give", to=A2, items={"food": 50})))  # insufficient_resources
    e.state.agents[A2].location = "loc-market"
    seen.add(_reason(act(e, A1, "give", to=A2, items={"food": 1})))  # unreachable
    seen.add(_reason(act(e, A1, "trade.accept", tx_id="tx-01JF3ZQ8K7N2FW9P3GXAQ4HYBR")))  # target_unavailable
    seen.add(  # cross_town_unreachable: no road to town-b is known
        _reason(
            act(
                e,
                A1,
                "communication.send",
                channel="cross_town_direct",
                recipients=["agent-town-b-001"],
                text="hi",
            )
        )
    )

    e.state.agents[A1].activity = None
    e.state.rules.append(
        WorldRule(rule_id="rule-01JF3ZQ8K7N2FW9P3GXAQ4HYBR", action_type="rest", text="no resting")
    )
    out = act(e, A1, "rest", ticks=1)
    seen.add(_reason(out))
    assert "governance.violation_attempted" in types(out)
    e.state.rules.clear()

    for _ in range(e.cfg.communication.rate_per_agent.count + 1):
        out = act(e, A1, "communication.send", channel="local", text="hi")
    seen.add(_reason(out))  # rate_limited

    # expired: proposal past its expiry tick
    grant(e, A3, {"wood": 2})
    tx = act(e, A3, "trade.propose", to="agent-town-a-004", offer={"wood": 1}, request={})[-1].correlation_id
    e.state.tick = e.state.trades[tx].expires_at_tick + 1
    seen.add(_reason(act(e, "agent-town-a-004", "trade.accept", tx_id=tx)))

    # node_depleted and conflict_lost
    node = "node:node-quarry-1"
    for a in (A1, A3):
        e.state.agents[a].location = "loc-quarry"
        e.state.agents[a].activity = None
    e.ledger.destroy(node, {"stone": e.state.qty(node, "stone") - 3}, "test")
    e.ledger.take_changes()
    e.state.tick += 1
    out = e.resolve(
        [
            proposal(e, A1, "gather", node_id="node-quarry-1", resource="stone", qty=3),
            proposal(e, A3, "gather", node_id="node-quarry-1", resource="stone", qty=3),
        ],
        e.state.tick,
    )
    seen |= {em.payload.reason for em in out if em.event_type == "world.action_rejected"}
    free(e, A1)
    e.state.tick += 1
    seen.add(_reason(act(e, A1, "gather", node_id="node-quarry-1", resource="stone", qty=1)))

    # actor_unavailable: busy agent
    e.state.agents[A1].activity = e.state.agents[A3].activity or e.state.agents[A1].activity
    act(e, A2, "rest", ticks=3)
    seen.add(_reason(act(e, A2, "wait")))

    assert seen == {r.value for r in RejectionReason}, sorted({r.value for r in RejectionReason} - seen)


def test_resolution_order_is_seeded():
    def run(seed):
        e = make_engine(seed=seed)
        props = [proposal(e, a, "wait") for a in (A1, A2, A3, "agent-town-a-004")]
        owner = {p.proposal_id: p.agent_id for p in props}
        out = e.resolve(props, 1)
        return [(owner[em.payload.proposal_id], em.payload.resolution_index) for em in out]

    assert run(5) == run(5)
    assert sorted(i for _, i in run(5)) == [0, 1, 2, 3]
