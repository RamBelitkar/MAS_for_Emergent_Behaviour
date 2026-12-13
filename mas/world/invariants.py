"""World invariants (README_WORLD_ENGINE §8). Run by tests and, in debug mode, by the runtime."""

from __future__ import annotations

from mas.contracts.config import TownConfig
from mas.world.state import WorldState, split_holder

COIN_SOURCES = {"endowment", "import"}  # import: arrived from another town (exported there)


class InvariantViolation(AssertionError):
    pass


def check(state: WorldState, cfg: TownConfig) -> list[str]:
    """Return every violated invariant (empty list = all hold)."""
    problems: list[str] = []
    resources = {r.id for r in cfg.resources}
    locations = {loc.id for loc in cfg.world_template.locations}

    # No negative holdings; only known resources.
    for key, bucket in state.holdings.items():
        for res, q in bucket.items():
            if q < 0:
                problems.append(f"{key} holds {q} {res}")
            if res not in resources:
                problems.append(f"{key} holds unknown resource {res}")

    # Node levels within [0, capacity].
    for nid, node in state.nodes.items():
        level = state.qty(f"node:{nid}", node.resource)
        if not 0 <= level <= node.capacity:
            problems.append(f"node {nid} level {level} outside [0, {node.capacity}]")

    # Conservation: total held = created - destroyed, per resource.
    for res in sorted(resources | set(state.created) | set(state.destroyed)):
        made = sum(state.created.get(res, {}).values())
        gone = sum(state.destroyed.get(res, {}).values())
        if state.total(res) != made - gone:
            problems.append(f"{res}: held {state.total(res)} != created {made} - destroyed {gone}")

    # Coins come only from configured world sources.
    bad = set(state.created.get("coins", {})) - COIN_SOURCES
    if bad:
        problems.append(f"coins created by {sorted(bad)}")

    # Escrow and market holdings belong to open trades / orders.
    for key, bucket in state.holdings.items():
        if not any(bucket.values()):
            continue
        kind, ident = split_holder(key)
        if kind == "escrow" and not (
            (ident in state.trades and state.trades[ident].status == "open")
            or (ident in state.xtrades and state.xtrades[ident].status in ("proposed", "accepted"))
        ):
            problems.append(f"escrow {ident} holds items but the trade is not open")
        if kind == "transit" and not (ident in state.xtrades and state.xtrades[ident].status == "committed"):
            problems.append(f"transit {ident} holds items but no cross-town trade is in delivery")
        if kind == "market" and ident not in state.orders:
            problems.append(f"market reservation {ident} has no open order")

    # Every agent is at exactly one known location (travel keeps the origin until arrival).
    for aid, agent in state.agents.items():
        if agent.location not in locations:
            problems.append(f"{aid} at unknown location {agent.location}")
        act = agent.activity
        if act is not None and act.kind == "travel" and act.data.get("to") not in locations:
            problems.append(f"{aid} travelling to unknown location")
        for need, v in agent.needs.items():
            if not 0.0 <= v <= 1.0:
                problems.append(f"{aid} need {need}={v} outside [0, 1]")
        if not (0.0 <= agent.energy <= 1.0 and 0.0 <= agent.health <= 1.0):
            problems.append(f"{aid} energy/health outside [0, 1]")
    return problems


def assert_ok(state: WorldState, cfg: TownConfig) -> None:
    problems = check(state, cfg)
    if problems:
        raise InvariantViolation("; ".join(problems[:10]))
