"""Initial world state from a resolved town config (README_WORLD_SIMULATION, README_AGENT_PERSONALITY).

Everything here is seeded: the same config and seed give the same initial state.
"""

from __future__ import annotations

import math

import numpy as np

from mas.contracts.agent import AgentIdentity, Traits
from mas.contracts.config import TownConfig
from mas.contracts.config.sections import (
    BetaDist,
    FixedDist,
    NormalDist,
    PopulationSection,
    UniformDist,
)
from mas.rng import make_rng
from mas.world.state import AgentState, Ledger, NodeState, WorldState, holder

RESOURCE_LEVEL = {"scarce": 0.5, "normal": 1.0, "abundant": 1.5}

# Skills a role starts with (README_AGENT_ROLES_AND_WORKING §4). Roles are starting conditions,
# not instructions: every agent may still use every action.
ROLE_SKILLS: dict[str, dict[str, float]] = {
    "specialist.gatherer": {"gathering": 0.5},
    "specialist.builder": {"building": 0.5, "crafting": 0.3},
    "specialist.trader": {"trading": 0.5},
    "specialist.researcher": {"research": 0.5},
    "specialist.caretaker": {"herbalism": 0.5},
}


class SetupError(ValueError):
    """The config asks for something the current milestone cannot set up."""


def allocate_roles(pop: PopulationSection, rng: np.random.Generator) -> list[str]:
    """Exact role counts by largest remainder, then shuffled (seeded)."""
    roles = sorted(pop.role_mix)
    raw = {r: pop.role_mix[r] * pop.count for r in roles}
    counts = {r: math.floor(v) for r, v in raw.items()}
    left = pop.count - sum(counts.values())
    for r in sorted(roles, key=lambda r: (-(raw[r] - counts[r]), r))[:left]:
        counts[r] += 1
    out = [r for r in roles for _ in range(counts[r])]
    rng.shuffle(out)
    return out


def _phi(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def sample_traits(pop: PopulationSection, rng: np.random.Generator) -> list[Traits]:
    names = list(pop.traits)
    n = len(names)
    if pop.correlations is not None and n:
        corr = np.array(pop.correlations, dtype=float)
        chol = np.linalg.cholesky(corr)
        z = rng.standard_normal((pop.count, n)) @ chol.T
    else:
        z = rng.standard_normal((pop.count, n))
    out: list[Traits] = []
    for i in range(pop.count):
        values: dict[str, float] = {}
        for j, name in enumerate(names):
            dist = pop.traits[name]
            zij = float(z[i, j])
            if isinstance(dist, NormalDist):
                v = dist.mean + dist.sd * zij
                v = min(max(v, dist.clip[0]), dist.clip[1])
            elif isinstance(dist, UniformDist):
                v = dist.low + (dist.high - dist.low) * _phi(zij)
            elif isinstance(dist, FixedDist):
                v = dist.value
            elif isinstance(dist, BetaDist):
                if pop.correlations is not None:
                    raise SetupError(f"trait {name}: correlations are not supported for beta distributions")
                v = float(rng.beta(dist.alpha, dist.beta))
            else:  # pragma: no cover - exhaustive
                raise SetupError(f"unknown distribution for {name}")
            values[name] = round(min(max(v, 0.0), 1.0), 4)
        out.append(Traits(**values))
    return out


def assign_model(pop: PopulationSection, agent_id: str, role: str, rng: np.random.Generator) -> str:
    ma = pop.model_assignment
    if ma.strategy in ("single", "per_town"):
        assert ma.profile is not None
        return ma.profile
    if ma.strategy == "weighted":
        ids = sorted(ma.weights)
        w = np.array([ma.weights[i] for i in ids])
        return ids[int(rng.choice(len(ids), p=w / w.sum()))]
    if ma.strategy == "per_role":
        if role not in ma.per_role:
            raise SetupError(f"model_assignment.per_role has no profile for role {role!r}")
        return ma.per_role[role]
    if agent_id in ma.explicit:
        return ma.explicit[agent_id]
    if ma.profile:
        return ma.profile
    raise SetupError(f"model_assignment.explicit has no profile for {agent_id}")


def endowments(cfg: TownConfig, count: int, rng: np.random.Generator) -> list[dict[str, int]]:
    base = {r: q for r, q in sorted(cfg.economy.starting_endowment.items()) if q > 0}
    if not cfg.economy.currency_enabled:
        base.pop("coins", None)
    ineq = cfg.economy.endowment_inequality
    if ineq <= 0:
        return [dict(base) for _ in range(count)]
    # Pareto-distributed wealth multipliers (shape 1/ineq), normalised to mean 1.
    w = 1.0 + rng.pareto(1.0 / ineq + 1.0, size=count)
    w = w / w.mean()
    return [{r: round(q * float(wi)) for r, q in base.items() if round(q * float(wi)) > 0} for wi in w]


def build_initial_state(cfg: TownConfig, seed: int) -> WorldState:
    town_id = cfg.town.town_id
    pop = cfg.population
    if pop.agent_kind == "mock_scenario":
        raise SetupError("agent_kind 'mock_scenario' arrives with observer calibration (M7)")
    if cfg.world.population_processes.births or cfg.world.population_processes.arrivals:
        raise SetupError("births and arrivals are not implemented yet; keep population_processes off")

    state = WorldState(town_id=town_id)
    ledger = Ledger(state)
    mult = RESOURCE_LEVEL[cfg.world.resource_level]

    for nd in cfg.world_template.nodes:
        cap = max(1, round(nd.capacity * mult))
        state.nodes[nd.id] = NodeState(
            id=nd.id,
            location=nd.location,
            resource=nd.resource,
            capacity=cap,
            base=nd.regen.base * mult,
            per_season={str(k): v for k, v in nd.regen.per_season.items()},
            skill=nd.skill,
        )
        level = min(cap, round(nd.level * mult))
        ledger.create(holder("node", nd.id), {nd.resource: level}, "initial")
        state.nodes[nd.id].reported_level = level

    rng = make_rng(seed, town_id, "population")
    roles = allocate_roles(pop, rng)
    traits = sample_traits(pop, rng)
    gifts = endowments(cfg, pop.count, rng)
    homes = [loc.id for loc in cfg.world_template.locations if loc.kind == "residential"]
    start = homes[0] if homes else cfg.world_template.locations[0].id
    node_ids = sorted(state.nodes)
    recipe_ids = sorted(r.id for r in cfg.recipes)
    know = pop.knowledge

    for i in range(pop.count):
        agent_id = f"agent-{town_id}-{i + 1:03d}"
        role = roles[i]
        n_nodes = min(len(node_ids), max(1, round(know.known_nodes_fraction * len(node_ids))))
        lo, hi = know.known_recipes.min, max(know.known_recipes.min, know.known_recipes.max)
        n_recipes = min(len(recipe_ids), int(rng.integers(lo, hi + 1)))
        known_nodes = sorted(rng.choice(node_ids, size=n_nodes, replace=False).tolist()) if node_ids else []
        known_recipes = (
            sorted(rng.choice(recipe_ids, size=n_recipes, replace=False).tolist()) if n_recipes else []
        )
        identity = AgentIdentity(
            agent_id=agent_id,
            town_id=town_id,
            display_name=f"Resident {i + 1:03d}",
            role_ids=[role],
            model_profile_id=assign_model(pop, agent_id, role, rng),
        )
        state.agents[agent_id] = AgentState(
            identity=identity,
            traits=traits[i],
            skills=dict(ROLE_SKILLS.get(role, {})),
            location=start,
            known_nodes=known_nodes,
            known_recipes=known_recipes,
        )
        ledger.create(holder("agent", agent_id), gifts[i], "endowment")
    ledger.take_changes()
    return state
