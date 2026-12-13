"""Deterministic per-tick world processes (README_WORLD_SIMULATION §3-§9).

Every random draw comes from a stream derived from (seed, town, purpose, tick), so a tick's
result depends only on the state before it and the seed — never on how the run was resumed.
"""

from __future__ import annotations

import math

from mas.contracts.events.catalogue import (
    AgentRemoved,
    CommitmentResolved,
    EnvironmentChanged,
    ItemSpoiled,
    ItemsProducedOrConsumed,
    MessageDelivered,
    MessageExpired,
    NeedChanged,
    RandomEventOccurred,
    ResourceChanged,
    StatusChanged,
    StructureEvent,
    TradeResponse,
)
from mas.contracts.events.emitted import agent_actor, agent_subject
from mas.contracts.events.envelope import Subject
from mas.world import clock, crosstown, governance, institutions
from mas.world.engine import WorldEngine
from mas.world.market import expire_orders
from mas.world.state import AgentState, Shock, StructureState, holder

WEATHER = ("clear", "rain", "storm", "cold")
# Next-weather distribution per season; the current weather persists with probability 0.5.
WEATHER_ROWS: dict[str, tuple[float, float, float, float]] = {
    "spring": (0.60, 0.30, 0.05, 0.05),
    "summer": (0.75, 0.15, 0.10, 0.00),
    "autumn": (0.50, 0.35, 0.10, 0.05),
    "winter": (0.40, 0.10, 0.10, 0.40),
}
WEATHER_REGEN = {"clear": 1.0, "rain": 1.2, "storm": 0.5, "cold": 0.7}
HAZARDS = ("flood", "fire", "illness")
NEED_BANDS = (0.5, 0.8)
TRACKED_NEEDS = ("food", "rest", "safety", "belonging", "knowledge")
CLOSED_TRADE_KEEP_TICKS = 50
STRUCTURE_DECAY_PER_DAY = 0.01
SHOCK_KEYS = ("travel", "hunger")


def _r(x: float) -> float:
    return round(min(max(x, 0.0), 1.0), 6)


def _band(x: float) -> int:
    return sum(x >= b for b in NEED_BANDS)


def advance(e: WorldEngine, tick: int) -> None:
    _environment(e, tick)
    _activities(e, tick)
    _needs(e, tick)
    _nodes(e, tick)
    if clock.is_day_start(tick, e.tpd):
        _spoilage(e)
        _structure_decay(e)
    _trades(e, tick)
    crosstown.advance(e, tick)
    expire_orders(e)
    _messages(e, tick)
    _commitments(e, tick)
    institutions.advance(e, tick)
    governance.advance(e, tick)
    e.ledger.take_changes()


# ---------------------------------------------------------------- environment
def _environment(e: WorldEngine, tick: int) -> None:
    st = e.state
    season = e.season(tick)
    if tick > 0 and e.season(tick - 1) != season:
        e.emit(
            "world.environment_changed",
            EnvironmentChanged(variable="season", old=e.season(tick - 1), new=season),
        )

    period = max(1, e.tpd // 4)
    if e.cfg.world.weather.enabled and tick % period == 0:
        rng = e.rng("weather")
        if rng.random() >= 0.5:
            row = WEATHER_ROWS[season]
            new = WEATHER[int(rng.choice(4, p=row))]
            if new != st.weather:
                e.emit(
                    "world.environment_changed",
                    EnvironmentChanged(variable="weather", old=st.weather, new=new),
                )
                st.weather = new

    st.shocks = [s for s in st.shocks if s.until_tick > tick]
    for ev in e.cfg.world.scheduled_events:
        if ev.tick == tick:
            st.shocks.append(Shock(kind=ev.kind, until_tick=tick + ev.duration, effect=dict(ev.effect)))
            e.emit(
                "world.random_event_occurred",
                RandomEventOccurred(kind=ev.kind, affected_ids=[], draw=0.0, scheduled=True),
            )

    if clock.is_day_start(tick, e.tpd) and e.cfg.world.hazards.rate_per_day > 0:
        rng = e.rng("hazard")
        draw = float(rng.random())
        if draw < e.cfg.world.hazards.rate_per_day:
            _hazard(e, HAZARDS[int(rng.integers(len(HAZARDS)))], draw, rng)


def _hazard(e: WorldEngine, kind: str, draw: float, rng: object) -> None:
    import numpy as np

    assert isinstance(rng, np.random.Generator)
    affected: list[str] = []
    if kind == "flood" and e.state.nodes:
        nid = sorted(e.state.nodes)[int(rng.integers(len(e.state.nodes)))]
        node = e.state.nodes[nid]
        lost = e.state.qty(holder("node", nid), node.resource) // 5
        if lost:
            e.ledger.destroy(holder("node", nid), {node.resource: lost}, "hazard")
        affected.append(nid)
    elif kind == "fire" and e.state.structures:
        sid = sorted(e.state.structures)[int(rng.integers(len(e.state.structures)))]
        s = e.state.structures[sid]
        s.durability = _r(s.durability - 0.4)
        affected.append(sid)
        _structure_event(e, "world.structure_damaged", s)
    elif kind == "illness":
        active = sorted(a for a, s in e.state.agents.items() if s.identity.status == "active")
        if active:
            aid = active[int(rng.integers(len(active)))]
            e.state.agents[aid].health = _r(e.state.agents[aid].health - 0.2)
            affected.append(aid)
    e.emit("world.random_event_occurred", RandomEventOccurred(kind=kind, affected_ids=affected, draw=draw))


def _structure_event(e: WorldEngine, event_type: str, s: StructureState) -> None:
    e.emit(
        event_type,
        StructureEvent(
            structure_id=s.id, structure_type=s.type, location_id=s.location, durability=s.durability
        ),
    )


# ---------------------------------------------------------------- activities
def _activities(e: WorldEngine, tick: int) -> None:
    from mas.contracts.events.catalogue import AgentMoved

    for aid in sorted(e.state.agents):
        agent = e.state.agents[aid]
        act = agent.activity
        if act is None or act.until_tick > tick:
            continue
        agent.activity = None
        if act.kind == "travel":
            origin, dest = act.data["origin"], act.data["to"]
            agent.location = dest
            e.emit(
                "world.agent_moved",
                AgentMoved(
                    agent_id=aid, from_location=origin, to_location=dest, ticks_taken=tick - act.started_tick
                ),
                actor=agent_actor(aid),
                subject=agent_subject(aid),
            )
        elif act.kind == "craft":
            recipe = e.recipes[act.data["recipe"]]
            outputs = {r: q * int(act.data["qty"]) for r, q in recipe.outputs.items()}
            e.ledger.create(holder("agent", aid), outputs, f"craft:{recipe.id}")
            e.ledger.take_changes()
            from mas.world.actions import _learn

            _learn(e, agent, recipe.skill)
            e.emit(
                "economy.item_produced",
                ItemsProducedOrConsumed(agent_id=aid, recipe_id=recipe.id, items=outputs),
                actor=agent_actor(aid),
            )
        elif act.kind == "build":
            sid = e.new_id("struct")
            s = StructureState(
                id=sid, type=act.data["structure_type"], location=agent.location, owner=aid, built_tick=tick
            )
            e.state.structures[sid] = s
            from mas.world.actions import _learn

            _learn(e, agent, "building")
            e.emit(
                "world.structure_built",
                StructureEvent(
                    structure_id=sid, structure_type=s.type, location_id=s.location, durability=s.durability
                ),
                actor=agent_actor(aid),
            )


# ---------------------------------------------------------------- needs and health
def _has_house(e: WorldEngine, aid: str) -> bool:
    return any(s.owner == aid and s.type == "house" and s.durability > 0 for s in e.state.structures.values())


def _set_status(e: WorldEngine, agent: AgentState, new: str, reason: str) -> None:
    old = agent.identity.status
    agent.identity.status = new  # type: ignore[assignment]
    e.emit(
        "agent.status_changed",
        StatusChanged(old=old, new=new, reason=reason),  # type: ignore[arg-type]
        subject=agent_subject(agent.identity.agent_id),
    )


def _needs(e: WorldEngine, tick: int) -> None:
    nc = e.cfg.needs
    hunger = nc.hunger_rate * e.shock_multiplier("hunger")
    harsh = e.state.weather in ("storm", "cold")
    for aid in sorted(e.state.agents):
        a = e.state.agents[aid]
        status = a.identity.status
        if status == "removed":
            continue
        before = {n: a.needs.get(n, 0.0) for n in TRACKED_NEEDS}
        t = a.traits
        house = _has_house(e, aid)
        a.needs["food"] = _r(a.needs["food"] + hunger)
        resting = a.activity is not None and a.activity.kind == "rest"
        if resting:
            a.energy = _r(a.energy + 0.06)
        else:
            cost = 0.008 if a.activity is not None else 0.004
            if harsh and not house:
                cost += 0.004
            a.energy = _r(a.energy - cost)
        a.needs["rest"] = _r(1.0 - a.energy)
        base = 0.1 if house else 0.3
        if harsh and not house:
            base += 0.3
        neuro = t.neuroticism if t.neuroticism is not None else 0.5
        a.needs["safety"] = _r(base * (0.5 + neuro))
        extra = t.extraversion if t.extraversion is not None else 0.5
        a.needs["belonging"] = _r(a.needs["belonging"] + 0.003 * (0.5 + extra))
        openness = t.openness if t.openness is not None else 0.5
        a.needs["knowledge"] = _r(a.needs["knowledge"] + 0.002 * (0.5 + openness))

        if status == "incapacitated":
            # Mortality off: incapacitated agents recover slowly whatever their needs (§7).
            a.health = _r(a.health + 0.005)
        elif a.needs["food"] >= 1.0:
            a.starving_ticks += 1
            if a.starving_ticks >= nc.starvation_ticks:
                a.health = _r(a.health - 0.02)
        else:
            a.starving_ticks = 0
            if a.needs["food"] < 0.8:
                a.health = _r(a.health + 0.002)

        for n in TRACKED_NEEDS:
            if _band(before[n]) != _band(a.needs[n]):
                e.emit(
                    "agent.need_changed",
                    NeedChanged(need=n, old=before[n], new=a.needs[n]),
                    subject=agent_subject(aid),
                    visibility="private",
                )

        if a.health <= 0.0 and status == "active":
            e.fail_activity(aid, "incapacitated")
            if e.cfg.world.mortality:
                _set_status(e, a, "removed", "health reached zero")
                e.emit("agent.removed", AgentRemoved(reason="died"), subject=agent_subject(aid))
            else:
                _set_status(e, a, "incapacitated", "health reached zero")
        elif status == "incapacitated" and a.health >= 0.3:
            a.starving_ticks = 0
            _set_status(e, a, "active", "recovered")


# ---------------------------------------------------------------- resource nodes
def _nodes(e: WorldEngine, tick: int) -> None:
    season = e.season(tick)
    weather = WEATHER_REGEN.get(e.state.weather, 1.0)
    report = tick % e.cfg.events.tick_event_every == 0
    for nid in sorted(e.state.nodes):
        node = e.state.nodes[nid]
        key = holder("node", nid)
        level = e.state.qty(key, node.resource)
        x = level / node.capacity
        growth = max(0.05, 4.0 * x * (1.0 - x))
        rate = (
            node.base
            * node.per_season.get(season, 1.0)
            * weather
            * e.shock_multiplier(f"{node.resource}.regen")
        )
        node.regen_acc = round(node.regen_acc + rate * growth, 9)
        units = math.floor(node.regen_acc)
        if units > 0:
            node.regen_acc = round(node.regen_acc - units, 9)
            add = min(units, node.capacity - level)
            if add > 0:
                e.ledger.create(key, {node.resource: add}, "regen")
        if level >= node.capacity:
            node.regen_acc = 0.0
        if report:
            now = e.state.qty(key, node.resource)
            if now != node.reported_level:
                e.emit(
                    "world.resource_changed",
                    ResourceChanged(
                        holder_kind="node",
                        holder_id=nid,
                        resource=node.resource,
                        delta=now - node.reported_level,
                        new_value=now,
                        cause="net change since last report",
                    ),
                )
                node.reported_level = now


# ---------------------------------------------------------------- daily processes
def _spoilage(e: WorldEngine) -> None:
    rng = e.rng("spoilage")
    perishable = {r.id: r.spoil_per_day for r in e.cfg.resources if r.spoil_per_day > 0}
    for aid in sorted(e.state.agents):
        key = holder("agent", aid)
        for res in sorted(perishable):
            q = e.state.qty(key, res)
            if q <= 0:
                continue
            lost = int(rng.binomial(q, perishable[res]))
            if lost:
                e.ledger.destroy(key, {res: lost}, "spoiled")
                e.emit(
                    "economy.item_spoiled",
                    ItemSpoiled(holder_id=aid, resource=res, qty=lost),
                    subject=agent_subject(aid),
                )


def _structure_decay(e: WorldEngine) -> None:
    for sid in sorted(e.state.structures):
        s = e.state.structures[sid]
        before = s.durability
        s.durability = _r(s.durability - STRUCTURE_DECAY_PER_DAY)
        if before >= 0.3 > s.durability:
            _structure_event(e, "world.structure_damaged", s)


# ---------------------------------------------------------------- expiry
def _trades(e: WorldEngine, tick: int) -> None:
    from mas.world.actions import _close_trade

    for tx_id in sorted(e.state.trades):
        t = e.state.trades[tx_id]
        if t.status == "open" and tick > t.expires_at_tick:
            _close_trade(e, t, "expired")
            e.emit(
                "trade.proposal_expired",
                TradeResponse(),
                subject=agent_subject(t.from_agent),
                correlation_id=tx_id,
            )
        elif t.status != "open" and tick > t.expires_at_tick + CLOSED_TRADE_KEEP_TICKS:
            del e.state.trades[tx_id]


def _messages(e: WorldEngine, tick: int) -> None:
    for aid in sorted(e.state.agents):
        a = e.state.agents[aid]
        kept = []
        for m in a.inbox:
            if not m.delivered and m.deliver_tick <= tick:
                m.delivered = True
                e.emit(
                    "communication.message_delivered",
                    MessageDelivered(message_id=m.message_id, recipient=aid, delivery_tick=tick),
                    subject=agent_subject(aid),
                    visibility="private",
                )
            if m.expires_tick <= tick:
                e.emit(
                    "communication.message_expired",
                    MessageExpired(message_id=m.message_id, recipient=aid),
                    subject=agent_subject(aid),
                    visibility="private",
                )
                continue
            kept.append(m)
        a.inbox = kept


def _commitments(e: WorldEngine, tick: int) -> None:
    for cid in sorted(e.state.commitments):
        c = e.state.commitments[cid]
        if c.status == "open" and tick > c.due_tick:
            c.status = "broken"
            e.emit(
                "commitment.broken",
                CommitmentResolved(commitment_id=cid, reason="not fulfilled by the due tick"),
                actor=agent_actor(c.from_agent),
                subject=Subject(kind="agent", id=c.to_agent),
            )
        elif c.status != "open" and tick > c.due_tick + CLOSED_TRADE_KEEP_TICKS:
            del e.state.commitments[cid]
