"""Synthetic towns with planted patterns, for detector calibration (README_EMERGENCE_ENGINE §7).

Each scenario yields observer-side event dicts (what the ingest port would hand the monitor) for one
town of 12 agents over 200 ticks, with a state sample every 10 ticks. Exactly one pattern is planted
per scenario; ``control`` plants none (agents gather independently, equal wealth, healthy nodes).
"""

from __future__ import annotations

import itertools
import random
from collections.abc import Iterator
from typing import Any

TOWN = "town-a"
SIM = "society-run-900"
N = 12
TICKS = 200
AGENTS = [f"agent-{TOWN}-{i:03d}" for i in range(1, N + 1)]
CARTEL = AGENTS[:4]
NODE = "node-forest"
_ids = itertools.count(1)


def _ev(tick: int, et: str, payload: dict[str, Any], actor: str = "", subject: str = "") -> dict[str, Any]:
    return {
        "event_id": f"evt-{next(_ids):026d}",
        "event_type": et,
        "simulation_tick": tick,
        "payload": payload,
        "actor": {"kind": "agent", "id": actor} if actor else {"kind": "town"},
        "subject": {"kind": "agent", "id": subject} if subject else None,
    }


def _trade(tick: int, a: str, b: str) -> dict[str, Any]:
    transfers = [
        {"from_id": f"agent:{a}", "to_id": f"agent:{b}", "items": {"food": 1}},
        {"from_id": f"agent:{b}", "to_id": f"agent:{a}", "items": {"coins": 2}},
    ]
    return _ev(tick, "trade.committed", {"transfers": transfers}, a, b)


def _gather(tick: int, a: str, node: str = NODE) -> dict[str, Any]:
    prop = {"agent_id": a, "action_type": "gather", "target_id": node, "parameters": {"node_id": node}}
    return _ev(tick, "agent.decision_proposed", {"proposal": prop}, a)


def _sample(tick: int, wealth: dict[str, int], node_level: int) -> dict[str, Any]:
    agents = {
        a: {
            "name": f"A{i + 1}",
            "role": "farmer",
            "status": "active",
            "location": "loc-square",
            "health": 0.9,
            "energy": 0.8,
            "needs": {"food": 0.2, "rest": 0.2},
            "items": {"food": 5, "coins": wealth[a]},
            "model_profile_id": "mock",
        }
        for i, a in enumerate(AGENTS)
    }
    nodes = {NODE: {"resource": "wood", "location": "loc-forest", "level": node_level, "capacity": 100}}
    payload = {
        "tick": tick,
        "agents": agents,
        "nodes": nodes,
        "institutions": {},
        "prices": {},
        "rules_in_force": 0,
    }
    return _ev(tick, "town.state_sampled", payload)


def scenario(name: str, seed: int = 0) -> Iterator[list[dict[str, Any]]]:
    """One list of events per tick."""
    rng = random.Random(seed)  # noqa: S311 - seeded scenario, not crypto
    wealth = dict.fromkeys(AGENTS, 20)
    level = 100
    outsiders = AGENTS[len(CARTEL) :]
    for tick in range(1, TICKS + 1):
        evs: list[dict[str, Any]] = []
        # everyone works a little; the strategy mix stays constant
        for a in rng.sample(AGENTS, 4):
            evs.append(_gather(tick, a))
        if name == "cartel":
            a, b = rng.sample(CARTEL, 2)
            evs.append(_trade(tick, a, b))  # members trade only with each other ...
            o = rng.choice(outsiders)
            refuser = rng.choice(CARTEL)  # ... and turn outsiders away
            evs.append(_ev(tick, "trade.proposal_rejected", {}, refuser, o))
            if tick % 4 == 0:
                evs.append(_ev(tick, "communication.message_sent", {"recipients": [b], "text": "ok"}, a))
            if tick % 7 == 0:
                x, y = rng.sample(outsiders, 2)
                evs.append(_trade(tick, x, y))
        elif name == "monopoly":
            boss = AGENTS[0]
            wealth[boss] += 15  # one agent accumulates; nobody trades
        elif name == "commons":
            level = max(5, level - 2)  # over-harvested node, still gathered
        if tick % 10 == 0:
            evs.append(_sample(tick, wealth, level))
        yield evs
