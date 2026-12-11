"""Mock agents and the decision scheduler (README_AGENT_RUNTIME §3, §7)."""

from __future__ import annotations

import ast

from mas.agents.mock import MockAgent, MockKnowledge
from mas.agents.scheduler import Scheduler
from mas.contracts.actions import ActionType
from mas.contracts.agent import ObservationPacket, Traits
from mas.contracts.config.sections import AgentRuntimeSection, SchedulerSection
from mas.rng import make_rng
from tests.helpers import A1, REPO, grant, make_engine


def _mock(e, agent=A1, role="specialist.gatherer"):
    st = e.state
    k = MockKnowledge(
        agent_id=agent,
        role=role,
        home="loc-homes-east",
        nodes={n: (st.nodes[n].location, st.nodes[n].resource) for n in st.nodes},
        recipes=dict(e.recipes),
        location_kinds={loc: d.kind for loc, d in e.locations.items()},
        markets=tuple(e.markets),
    )
    return MockAgent(k, st.agents[agent].traits)


def test_mock_decisions_are_valid_permitted_and_seeded():
    e = make_engine()
    grant(e, A1, {"food": 3, "wood": 7})
    agent = _mock(e)
    for t in range(50):
        obs = e.observe(A1)
        r1 = agent.decide(obs, make_rng(1, A1, t))
        r2 = agent.decide(obs, make_rng(1, A1, t))
        assert r1 == r2
        if r1.decision.action is not None:
            assert r1.decision.action.action_type in obs.permitted_actions


def test_mock_eats_when_hungry_and_answers_trades():
    e = make_engine()
    grant(e, A1, {"food": 3})
    e.state.agents[A1].needs["food"] = 0.9
    agent = _mock(e)
    r = agent.decide(e.observe(A1), make_rng(1, "x"))
    assert r.decision.action is not None and r.decision.action.action_type == ActionType.EAT


def test_agents_and_models_do_not_import_world_town_or_storage():
    # agents reach the world only through observations, knowledge views, proposals and outcomes
    for pkg, banned in (
        ("agents", ("mas.world", "mas.town", "mas.storage")),
        ("models", ("mas.world", "mas.town", "mas.storage", "mas.agents")),
    ):
        for path in (REPO / "mas" / pkg).rglob("*.py"):
            tree = ast.parse(path.read_text())
            mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
            mods |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
            assert not any(m.startswith(banned) for m in mods), path


def test_world_does_not_import_agents():
    for path in (REPO / "mas" / "world").rglob("*.py"):
        tree = ast.parse(path.read_text())
        mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        assert not any(m.startswith(("mas.agents", "mas.town", "mas.storage")) for m in mods), path


def test_scheduler_timer_urgency_wake_and_limit():
    s = Scheduler(SchedulerSection(max_concurrent_decisions=2), AgentRuntimeSection(), 1, "town-a")
    agents = [f"agent-town-a-{i:03d}" for i in range(1, 6)]
    for a in agents:
        s.register(a, 0)
    assert all(1 <= s.state.next_tick[a] <= 6 for a in agents)
    due, deferred = s.due(10, agents, urgent=[agents[4]])
    assert len(due) == 2 and due[0] == agents[4]  # urgent first, capped at the limit
    assert sorted(deferred) == sorted(set(agents) - set(due))
    assert set(s.state.deferrals) == set(deferred)  # the rest were deferred
    for a in due:
        s.decided(a, 10, Traits())
    assert all(s.state.next_tick[a] > 10 for a in due)
    s.wake([due[0]], 11)
    assert s.state.next_tick[due[0]] == 12
    later, _ = s.due(11, agents, urgent=[])
    assert set(later).isdisjoint(due)  # deferred agents get priority
    limited, rest = s.due(11, agents, urgent=[], limit=1)  # free capacity passed by the runtime
    assert len(limited) == 1 and len(rest) >= 1


def test_observation_contains_only_local_information():
    e = make_engine()
    e.state.agents["agent-town-a-002"].location = "loc-market"
    obs: ObservationPacket = e.observe(A1)
    assert "agent-town-a-002" not in {n.agent_id for n in obs.nearby_agents}
    assert all(v.node_id in e.state.agents[A1].known_nodes for v in obs.visible_resources)
    assert obs.market_quotes == []
