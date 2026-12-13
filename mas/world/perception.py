"""Observation packets: what one agent can perceive (README_AGENT_LIFECYCLE step 1).

Only the agent's location, its inbox, the town board (when visible), its own body and the
outcomes of its own proposals. Lists are capped at ``lifecycle.observation.max_items``.
"""

from __future__ import annotations

from mas.contracts.agent import (
    GroupView,
    InboxItem,
    MarketQuote,
    NearbyAgent,
    ObservationPacket,
    OutcomeView,
    ProposalView,
    RuleView,
    SelfView,
    TradeOfferView,
    VisibleResource,
)
from mas.contracts.events.catalogue import MessageRead
from mas.contracts.events.emitted import agent_actor, agent_subject
from mas.contracts.vocabulary import agent_text
from mas.world import crosstown
from mas.world import institutions as im
from mas.world import rules as rules_mod
from mas.world.engine import WorldEngine
from mas.world.market import best_quotes
from mas.world.state import InstitutionState, RelationRecord, holder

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
        # the last few posts, plus the last two from other towns (they would scroll away unseen)
        recent = st.board[-3:]
        far = [p for p in st.board if p.sender not in st.agents and p not in recent][-2:]
        for post in reversed(far + recent):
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
    ]
    trades += [
        TradeOfferView(
            tx_id=x.tx_id,
            sender=x.from_agent,
            offer=x.offer,
            request=x.request,
            expires_at_tick=x.expires_at_tick,
        )
        for x in sorted(st.xtrades.values(), key=lambda x: x.tx_id)
        if x.role == "responder"
        and x.to_agent == agent_id
        and x.status == "received"
        and st.tick <= x.expires_at_tick
    ]
    trades = trades[:cap]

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
        rules_in_force=[
            RuleView(rule_id=r.rule_id, text=agent_text(rules_mod.describe(st, r)))
            for r in st.rules
            if (r.active(st.tick) or r.active_from_tick > st.tick) and rules_mod.in_reach(st, r, agent_id)
        ][:cap],
        groups=_groups(e, agent_id)[:cap],
        open_proposals=_proposals(e, agent_id)[:cap],
        relationship_record=_record(e, agent_id)[:cap],
        open_trades=trades,
        market_quotes=quotes[:cap],
        other_towns=crosstown.describe_towns(e)[:cap],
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


# ---------------------------------------------------------------- groups, proposals, history
def _group_view(e: WorldEngine, inst: InstitutionState, agent_id: str) -> GroupView:
    charter = im.charter_of(inst)
    member = agent_id in inst.members
    you = None
    if member:
        you = "founder" if agent_id in inst.founders else "member"
    elif agent_id in inst.invitees:
        you = "invited"
    elif agent_id in inst.applicants:
        you = "applicant"
    view = GroupView(
        group_id=inst.institution_id,
        name=inst.name,
        kind=inst.kind,
        purpose=inst.purpose,
        scope=inst.scope,
        status="forming" if inst.status == "forming" else "active",
        membership=charter.membership,
        decision_rule=charter.decision_rule,
        founders=im.current_founders(inst),
        founders_needed=im.founders_needed(e, inst) if inst.status == "forming" else 0,
        member_count=len(inst.members),
        you=you,  # type: ignore[arg-type]
        dues=dict(charter.dues) if charter.dues else None,
    )
    if member:
        view.members = sorted(inst.members)
        view.applicants = list(inst.applicants)
        view.offices = {
            o.office_id: (inst.offices[o.office_id].agent_id if o.office_id in inst.offices else None)
            for o in charter.offices
        }
        view.your_offices = sorted(oid for oid, h in inst.offices.items() if h.agent_id == agent_id)
        view.treasury = e.state.items(im.treasury_key(inst.institution_id))
    return view


def _groups(e: WorldEngine, agent_id: str) -> list[GroupView]:
    """Own groups first, then forming groups the agent is invited to, then other active groups."""
    st = e.state

    def rank(i: InstitutionState) -> int:
        if agent_id in i.members:
            return 0
        return 1 if agent_id in i.invitees else 2

    visible = [
        i
        for i in st.institutions.values()
        if i.status == "active"
        or (i.status == "forming" and (agent_id in i.members or agent_id in i.invitees))
    ]
    return [_group_view(e, i, agent_id) for i in sorted(visible, key=lambda i: (rank(i), i.institution_id))]


def _proposals(e: WorldEngine, agent_id: str) -> list[ProposalView]:
    out = []
    for pid, gp in sorted(e.state.gov_proposals.items()):
        if gp.status != "open":
            continue
        inst = e.state.institutions.get(gp.institution_id)
        if inst is None or (
            agent_id not in gp.eligible and agent_id != gp.author and agent_id not in inst.members
        ):
            continue
        tally = None
        if gp.ballot == "open":
            tally = {c: sum(1 for v in gp.votes.values() if v == c) for c in ("yes", "no", "abstain")}
        out.append(
            ProposalView(
                proposal_id=pid,
                group_id=gp.institution_id,
                author=gp.author,
                kind=gp.kind,
                text=gp.text,
                effect=gp.effect,
                method=gp.method,
                closes_at_tick=gp.closes_at_tick,
                can_vote=agent_id in gp.eligible
                and (agent_id not in gp.votes or e.cfg.governance.allow_revote),
                your_vote=gp.votes.get(agent_id),  # type: ignore[arg-type]
                tally=tally,
            )
        )
    return out


def _record_line(e: WorldEngine, other: str, r: RelationRecord, full: bool) -> str:
    name = e.state.agents[other].identity.display_name if other in e.state.agents else other
    if full:
        counts = {k: v for k, v in r.model_dump().items() if v}
        return f"{name} ({other}): {counts}"[:300]
    parts = [f"met at tick {r.first_met_tick}", f"{r.interactions} interactions"]
    if r.trades_completed or r.trades_rejected:
        parts.append(f"{r.trades_completed} exchanges, declined {r.trades_rejected} of your offers")
    if r.gifts_given or r.gifts_received:
        parts.append(f"you gave {r.gifts_given} gifts, received {r.gifts_received}")
    if r.promises_kept_by_other or r.promises_broken_by_other:
        parts.append(f"promises to you kept {r.promises_kept_by_other}, broken {r.promises_broken_by_other}")
    if r.harm_received:
        parts.append(f"took from you {r.harm_received} times")
    if r.votes_aligned or r.votes_opposed:
        parts.append(f"voted like you {r.votes_aligned} times, against {r.votes_opposed}")
    return f"{name} ({other}): " + "; ".join(parts)


def _record(e: WorldEngine, agent_id: str) -> list[str]:
    mode = e.cfg.relationships.show_objective_record
    if mode == "none":
        return []
    row = e.state.relations.get(agent_id, {})
    order = sorted(row.items(), key=lambda kv: (-kv[1].last_interaction_tick, kv[0]))
    return [_record_line(e, other, r, mode == "full") for other, r in order if r.interactions > 0]
