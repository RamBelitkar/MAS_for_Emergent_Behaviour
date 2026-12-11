"""Observation packets: what one agent can perceive (README_AGENT_LIFECYCLE step 1).

Only the agent's location, its inbox, the town board (when visible), its own body and the
outcomes of its own proposals. Lists are capped at ``lifecycle.observation.max_items``.
"""

from __future__ import annotations

from mas.contracts.agent import (
    InboxItem,
    MarketQuote,
    NearbyAgent,
    ObservationPacket,
    OutcomeView,
    RuleView,
    SelfView,
    TradeOfferView,
    VisibleResource,
)
from mas.contracts.events.catalogue import MessageRead
from mas.contracts.events.emitted import agent_actor, agent_subject
from mas.world.engine import WorldEngine
from mas.world.market import best_quotes
from mas.world.state import holder

ACTIVITY_LABEL = {
    "travel": "travelling",
    "craft": "crafting",
    "build": "building",
    "rest": "resting",
    "busy": "working",
}


def level_label(level: int, capacity: int) -> str:
    if level <= 0:
        return "empty"
    x = level / capacity
    if x < 0.25:
        return "low"
    if x < 0.6:
        return "some"
    return "plenty"


def observe(e: WorldEngine, agent_id: str) -> ObservationPacket:
    st = e.state
    a = st.agents[agent_id]
    cap = e.cfg.lifecycle.observation.max_items

    nearby = [
        NearbyAgent(
            agent_id=o.identity.agent_id,
            name=o.identity.display_name,
            activity=ACTIVITY_LABEL.get(o.activity.kind) if o.activity else None,
        )
        for oid, o in sorted(st.agents.items())
        if oid != agent_id and o.identity.status != "removed" and e.co_located(oid, agent_id)
    ][:cap]

    visible = [
        VisibleResource(
            node_id=n.id,
            resource=n.resource,
            level=level_label(st.qty(holder("node", n.id), n.resource), n.capacity),  # type: ignore[arg-type]
        )
        for n in sorted(st.nodes.values(), key=lambda n: n.id)
        if n.location == a.location and n.id in a.known_nodes
    ][:cap]

    delivered = [m for m in a.inbox if m.delivered]
    inbox = [
        InboxItem(message_id=m.message_id, sender=m.sender, text=m.text, channel=m.channel)  # type: ignore[arg-type]
        for m in reversed(delivered)
    ][:cap]

    outcomes = [
        OutcomeView(proposal_id=o.proposal_id, result=o.result, reason=o.reason)  # type: ignore[arg-type]
        for o in reversed(a.outcomes)
    ][:cap]

    public: list[str] = [f"Weather: {st.weather}."]
    loc_kind = e.locations[a.location].kind
    if e.cfg.communication.board_visibility == "always" or loc_kind == "public":
        for post in reversed(st.board[-3:]):
            name = st.agents[post.sender].identity.display_name if post.sender in st.agents else post.sender
            public.append(f"Board, {name}: {post.text}"[:300])

    trades = [
        TradeOfferView(
            tx_id=t.tx_id,
            sender=t.from_agent,
            offer=t.offer,
            request=t.request,
            expires_at_tick=t.expires_at_tick,
        )
        for t in sorted(st.trades.values(), key=lambda t: t.tx_id)
        if t.to_agent == agent_id and t.status == "open" and st.tick <= t.expires_at_tick
    ][:cap]

    quotes: list[MarketQuote] = []
    if a.location in e.markets and not (a.activity and a.activity.kind == "travel"):
        traded = {o.resource for o in st.orders.values() if o.market_id == a.location}
        traded |= set(st.last_prices.get(a.location, {}))
        for res in sorted(traded):
            bid, ask = best_quotes(e, a.location, res)
            quotes.append(
                MarketQuote(
                    market_id=a.location,
                    resource=res,
                    best_bid=bid,
                    best_ask=ask,
                    last_price=st.last_prices.get(a.location, {}).get(res),
                )
            )

    return ObservationPacket(
        tick=st.tick,
        time_of_day=e.time_of_day(),
        season=e.season(),
        self_view=SelfView(
            location=a.location,
            energy=round(a.energy, 3),
            health=round(a.health, 3),
            inventory=st.items(holder("agent", agent_id)),
            needs={k: round(v, 3) for k, v in sorted(a.needs.items())},
        ),
        nearby_agents=nearby,
        visible_resources=visible,
        inbox=inbox,
        outcomes=outcomes,
        recent_public_events=public,
        rules_in_force=[RuleView(rule_id=r.rule_id, text=r.text or r.kind) for r in st.rules][:cap],
        open_trades=trades,
        market_quotes=quotes[:cap],
        permitted_actions=e.permitted_actions(agent_id),
    )


def consume(e: WorldEngine, agent_id: str, packet: ObservationPacket) -> None:
    """After an observation was handed to the agent: shown messages are read, outcomes delivered."""
    a = e.state.agents[agent_id]
    shown = {m.message_id for m in packet.inbox}
    for m in a.inbox:
        if m.message_id in shown:
            e.emit(
                "communication.message_read",
                MessageRead(message_id=m.message_id, reader=agent_id),
                actor=agent_actor(agent_id),
                subject=agent_subject(agent_id),
                visibility="private",
            )
    a.inbox = [m for m in a.inbox if m.message_id not in shown]
    a.outcomes = []
