"""Shared helpers for world, agent and runtime tests."""

from __future__ import annotations

import itertools
from pathlib import Path
from typing import Any

from mas.config.loader import ResolvedTown, load_town
from mas.contracts.actions import ActionProposal, ActionType
from mas.contracts.events.emitted import Emitted
from mas.contracts.ids import new_id
from mas.rng import make_rng
from mas.world.engine import WorldEngine
from mas.world.setup import build_initial_state

REPO = Path(__file__).resolve().parents[1]
CONFIGS = REPO / "configs"
TOWN_A = CONFIGS / "towns" / "town-a.yaml"
A1, A2, A3, A4 = (f"agent-town-a-{i:03d}" for i in range(1, 5))

QUIET = {
    "world.weather.enabled": False,
    "world.hazards.rate_per_day": 0,
}

_ids = itertools.count(1)


def resolved(**sets: Any) -> ResolvedTown:
    return load_town(TOWN_A, root=CONFIGS, sets=sets)


def make_engine(seed: int = 1, **sets: Any) -> WorldEngine:
    """A town-a engine: 4 empty-handed agents at the square knowing every node and recipe; no skills,
    weather or hazards."""
    cfg = resolved(**{"population.count": 4, **QUIET, **sets}).config
    engine = WorldEngine(cfg, build_initial_state(cfg, seed), seed)
    for a in engine.state.agents.values():
        a.location = "loc-square"
        a.skills = {}
        a.known_nodes = sorted(engine.state.nodes)
        a.known_recipes = sorted(engine.recipes)
        key = f"agent:{a.identity.agent_id}"
        if engine.state.items(key):
            engine.ledger.destroy(key, engine.state.items(key), "test")  # start empty-handed
    engine.ledger.take_changes()
    return engine


def grant(engine: WorldEngine, agent: str, items: dict[str, int]) -> None:
    coins = {r: q for r, q in items.items() if r == "coins"}
    other = {r: q for r, q in items.items() if r != "coins"}
    if coins:
        engine.ledger.create(f"agent:{agent}", coins, "endowment")
    if other:
        engine.ledger.create(f"agent:{agent}", other, "test")
    engine.ledger.take_changes()


def proposal(engine: WorldEngine, agent: str, action: str, **params: Any) -> ActionProposal:
    return ActionProposal(
        proposal_id=new_id("prop", make_rng(0, "test-proposal", next(_ids))),
        agent_id=agent,
        action_type=ActionType(action),
        parameters=params,
        decision_started_tick=engine.state.tick,
        submitted_tick=engine.state.tick,
    )


def act(engine: WorldEngine, agent: str, action: str, **params: Any) -> list[Emitted]:
    """Resolve one proposal at the current tick and free the agent again afterwards."""
    out = engine.resolve([proposal(engine, agent, action, **params)], engine.state.tick)
    return out


def result(events: list[Emitted]) -> tuple[str, str | None]:
    """('accepted' | 'partial' | 'rejected', reason) of the first action outcome event."""
    for em in events:
        if em.event_type.startswith("world.action_"):
            kind = em.event_type.removeprefix("world.action_")
            return kind, getattr(em.payload, "reason", None)
    raise AssertionError("no action outcome event")


def types(events: list[Emitted]) -> list[str]:
    return [em.event_type for em in events]


def free(engine: WorldEngine, *agents: str) -> None:
    for a in agents:
        engine.state.agents[a].activity = None
