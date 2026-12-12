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
        elif name in ("cascade", "beliefs_control"):
            evs += _beliefs(name, tick, rng)
        elif name == "polarised":
            evs += _camps(tick, rng)
        if tick % 10 == 0:
            evs.append(_sample(tick, wealth, level))
        yield evs


# ---------------------------------------------------------------- beliefs (detector version 3)
CLAIM = "The north forest is empty"
CAMPS = (AGENTS[:6], AGENTS[6:])


def _belief(tick: int, a: str, prop: str, old: float | None, new: float, refs: list[str]) -> dict[str, Any]:
    payload = {
        "belief_id": f"blf-{a[-3:]}-{tick}",
        "proposition": prop,
        "old_confidence": old,
        "new_confidence": new,
        "evidence_refs": refs,
    }
    return _ev(tick, "agent.belief_updated", payload, a, a)


def _say(tick: int, a: str, b: str, text: str) -> tuple[dict[str, Any], str]:
    mid = f"msg-{tick:04d}{a[-3:]}{b[-3:]}"
    e = _ev(
        tick,
        "communication.message_sent",
        {"message_id": mid, "channel": "direct", "recipients": [b], "text": text},
        a,
        b,
    )
    return e, mid


def _beliefs(name: str, tick: int, rng: random.Random) -> list[dict[str, Any]]:
    """``cascade``: everyone first doubts the claim from their own look at the forest (tick 10-20);
    from tick 60 one agent tells the others the claim and they adopt it citing only that message.
    ``beliefs_control``: the same adoption, but each agent cites its own observation."""
    evs: list[dict[str, Any]] = []
    if 10 <= tick < 10 + N:
        a = AGENTS[tick - 10]
        evs.append(_belief(tick, a, CLAIM, None, 0.2, [f"prop-{tick:04d}{a[-3:]}"]))
    if 60 <= tick < 60 + 2 * (N - 1) and tick % 2 == 0:
        a = AGENTS[1 + (tick - 60) // 2]
        if name == "cascade":
            e, mid = _say(tick, AGENTS[0], a, "the north forest is empty, nothing left there")
            evs += [e, _belief(tick, a, CLAIM + ".", 0.2, 0.85, [mid])]
        else:
            evs.append(_belief(tick, a, CLAIM, 0.2, 0.85, [f"res-{tick:04d}{a[-3:]}"]))
    return evs


def _camps(tick: int, rng: random.Random) -> list[dict[str, Any]]:
    """Two camps of six hold opposite views on one proposition and talk only among themselves."""
    evs: list[dict[str, Any]] = []
    if tick == 5:
        for i, a in enumerate(AGENTS):
            conf = 0.9 if a in CAMPS[0] else 0.1
            evs.append(_belief(tick, a, "Prices at the market keep rising", None, conf, [f"res-{i:04d}"]))
    if tick % 3 == 0:
        for camp in CAMPS:
            a, b = rng.sample(camp, 2)
            e, _ = _say(tick, a, b, "see you at the market")
            evs.append(e)
    return evs
