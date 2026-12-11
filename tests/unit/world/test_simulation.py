"""World processes (README_WORLD_SIMULATION §14) and initial state."""

from __future__ import annotations

from mas.rng import make_rng
from mas.world import invariants
from mas.world.engine import WorldEngine
from mas.world.setup import allocate_roles, build_initial_state
from tests.helpers import resolved, types


def _run(seed: int, ticks: int, **sets):
    cfg = resolved(**sets).config
    e = WorldEngine(cfg, build_initial_state(cfg, seed), seed)
    events = []
    for t in range(1, ticks + 1):
        events += e.advance(t)
        events += e.resolve([], t)
        assert invariants.check(e.state, cfg) == [], t
    return e, events


def test_idle_world_is_deterministic():
    a, ev_a = _run(3, 1000)
    b, ev_b = _run(3, 1000)
    assert a.state.state_hash() == b.state.state_hash()
    assert [(x.event_type, x.payload) for x in ev_a] == [(x.event_type, x.payload) for x in ev_b]
    c, _ = _run(4, 1000)
    assert c.state.state_hash() != a.state.state_hash()


def test_node_levels_stay_within_capacity():
    e, _ = _run(1, 600, **{"world.resource_level": "abundant"})
    for nid, node in e.state.nodes.items():
        assert 0 <= e.state.qty(f"node:{nid}", node.resource) <= node.capacity


def test_scheduled_shock_appears_at_its_tick_in_every_repeat():
    shock = [{"tick": 50, "kind": "drought", "duration": 20, "effect": {"food.regen": 0.3}}]
    for seed in (1, 2, 3):
        e, events = _run(seed, 60, **{"world.scheduled_events": shock})
        hits = [x for x in events if x.event_type == "world.random_event_occurred" and x.payload.scheduled]
        assert len(hits) == 1 and hits[0].payload.kind == "drought"
        assert e.state.shocks and e.state.shocks[0].until_tick == 70


def test_weather_seasons_and_hazards_emit_events():
    _, events = _run(2, 24 * 45, **{"world.hazards.rate_per_day": 0.5})
    kinds = types(events)
    assert "world.environment_changed" in kinds
    assert "world.random_event_occurred" in kinds
    seasons = [
        x.payload.new
        for x in events
        if x.event_type == "world.environment_changed" and x.payload.variable == "season"
    ]
    assert seasons[:4] == ["summer", "autumn", "winter", "spring"]


def test_starvation_incapacitates_then_recovers_without_mortality():
    cfg = resolved(
        **{"population.count": 1, "needs.starvation_ticks": 5, "world.weather.enabled": False}
    ).config
    e = WorldEngine(cfg, build_initial_state(cfg, 1), 1)
    a = next(iter(e.state.agents.values()))
    a.needs["food"] = 1.0
    events = []
    for t in range(1, 400):
        events += e.advance(t)
    statuses = [x.payload.new for x in events if x.event_type == "agent.status_changed"]
    assert statuses[:2] == ["incapacitated", "active"]


def test_mortality_removes_agent():
    cfg = resolved(**{"population.count": 1, "needs.starvation_ticks": 2, "world.mortality": True}).config
    e = WorldEngine(cfg, build_initial_state(cfg, 1), 1)
    next(iter(e.state.agents.values())).needs["food"] = 1.0
    events = []
    for t in range(1, 200):
        events += e.advance(t)
    assert "agent.removed" in types(events)


def test_role_allocation_is_exact_and_seeded():
    pop = resolved(**{"population.count": 10}).config.population
    roles = allocate_roles(pop, make_rng(1, "x"))
    assert len(roles) == 10
    assert roles == allocate_roles(pop, make_rng(1, "x"))
    assert roles.count("resident.generalist") == 4


def test_initial_state_endowment_and_inequality():
    eq = build_initial_state(resolved().config, 1)
    coins = [eq.qty(f"agent:{a}", "coins") for a in eq.agents]
    assert len(set(coins)) == 1
    uneq = build_initial_state(resolved(**{"economy.endowment_inequality": 1.0}).config, 1)
    coins = [uneq.qty(f"agent:{a}", "coins") for a in uneq.agents]
    assert len(set(coins)) > 1
    assert set(uneq.created["coins"]) == {"endowment"}
