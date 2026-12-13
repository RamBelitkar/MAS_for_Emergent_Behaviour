"""Read-only views of a running town for the local API (README_TOWN_RUNTIME §6, README_TOWN_DASHBOARD).

Descriptive local state only. Secret ballots show tallies, never who voted what.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Literal

from mas.contracts.api import (
    AgentDetail,
    AgentSummary,
    Connectivity,
    InstitutionView,
    LocalMetrics,
    LocationView,
    NodeView,
    ObserverLinkView,
    PeerLinkView,
    TownStatus,
    WorldView,
)
from mas.town.runtime import TownRuntime
from mas.world import clock
from mas.world import rules as rules_mod
from mas.world.state import AgentState, holder


def _summary(rt: TownRuntime, aid: str, a: AgentState) -> dict[str, Any]:
    st = rt.engine.state
    return {
        "agent_id": aid,
        "name": a.identity.display_name,
        "role": a.identity.role_ids[0],
        "status": a.identity.status,
        "location": a.location,
        "activity": a.activity.kind if a.activity else None,
        "energy": round(a.energy, 3),
        "health": round(a.health, 3),
        "needs": {k: round(v, 3) for k, v in sorted(a.needs.items())},
        "inventory": st.items(holder("agent", aid)),
        "model_profile_id": a.identity.model_profile_id,
    }


def agent_summaries(rt: TownRuntime) -> list[AgentSummary]:
    return [
        AgentSummary(**_summary(rt, aid, a))
        for aid, a in sorted(rt.engine.state.agents.items())
        if a.identity.status != "removed"
    ]


def agent_detail(rt: TownRuntime, aid: str) -> AgentDetail | None:
    st = rt.engine.state
    a = st.agents.get(aid)
    if a is None:
        return None
    rels = sorted(st.relations.get(aid, {}).items(), key=lambda kv: (-kv[1].interactions, kv[0]))[:5]
    decisions: list[dict[str, Any]] = []
    for env in rt.store.recent_events(types=["agent.decision_proposed"], actor_id=aid, last=5):
        prop = env.payload["proposal"]
        decisions.append(
            {
                "tick": env.simulation_tick,
                "action": prop["action_type"],
                "intent": prop.get("intent_summary", ""),
            }
        )
    goals: list[str] = []
    plan: list[str] = []
    beliefs: list[str] = []
    memories: list[str] = []
    ar = rt.agent_runtime
    if ar is not None and aid in ar.state.minds:
        mind = ar.state.minds[aid]
        goals = [f"{g.description} ({g.priority:.1f})" for g in mind.goals]
        plan = list(mind.plan.steps) if mind.plan else []
        beliefs = [f"{b.proposition} ({b.confidence:.1f})" for b in mind.beliefs][:10]
        bank = ar.memory.banks.get(aid)
        if bank is not None:
            memories = [m.summary for m in sorted(bank.active(), key=lambda m: -m.tick)[:8]]
    return AgentDetail(
        **_summary(rt, aid, a),
        traits=a.traits.model_dump(mode="json", exclude_none=True),
        skills={k: round(v, 3) for k, v in sorted(a.skills.items())},
        relationships=[
            {
                "agent_id": other,
                "name": st.agents[other].identity.display_name if other in st.agents else other,
                **r.model_dump(),
            }
            for other, r in rels
        ],
        recent_outcomes=[o.model_dump() for o in a.outcomes[-5:]],
        recent_decisions=decisions,
        goals=goals,
        plan=plan,
        beliefs=beliefs,
        memories=memories,
        groups=sorted(
            i.name for i in st.institutions.values() if aid in i.members and i.status != "dissolved"
        ),
    )


def world_view(rt: TownRuntime) -> WorldView:
    cfg = rt.cfg
    st = rt.engine.state
    wt = cfg.world_template
    layout = wt.layout or {}
    names = {aid: a.identity.display_name for aid, a in st.agents.items()}
    proposals = []
    for g in sorted(st.gov_proposals.values(), key=lambda g: g.proposal_id)[-20:]:
        tally = Counter(g.votes.values())
        proposals.append(
            {
                "proposal_id": g.proposal_id,
                "institution_id": g.institution_id,
                "kind": g.kind,
                "text": g.text,
                "status": g.status,
                "method": g.method,
                "ballot": g.ballot,
                "closes_at_tick": g.closes_at_tick,
                "eligible": len(g.eligible),
                "tally": dict(sorted(tally.items())),
                "votes": {} if g.ballot == "secret" else dict(sorted(g.votes.items())),
            }
        )
    return WorldView(
        tick=st.tick,
        locations=[
            LocationView(
                location_id=loc.id,
                kind=loc.kind,
                x=float((layout.get(loc.id) or (0, 0))[0]),
                y=float((layout.get(loc.id) or (0, 0))[1]),
            )
            for loc in wt.locations
        ],
        edges=[(x, y, t) for x, y, t in wt.edges],
        nodes=[
            NodeView(
                node_id=n.id,
                location=n.location,
                resource=n.resource,
                level=st.qty(holder("node", n.id), n.resource),
                capacity=n.capacity,
            )
            for n in sorted(st.nodes.values(), key=lambda n: n.id)
        ],
        structures=[s.model_dump() for s in sorted(st.structures.values(), key=lambda s: s.id)],
        institutions=[
            InstitutionView(
                institution_id=i.institution_id,
                name=i.name,
                kind=i.kind,
                status=i.status,
                members=sorted(i.members),
                treasury=st.items(holder("institution", i.institution_id)),
                offices={o: [h.agent_id] for o, h in sorted(i.offices.items())},
            )
            for i in sorted(st.institutions.values(), key=lambda i: i.institution_id)
        ],
        proposals=proposals,
        rules=[
            {"rule_id": r.rule_id, "text": rules_mod.describe(st, r, names), "active": r.active(st.tick)}
            for r in st.rules
        ],
        last_prices={m: dict(sorted(p.items())) for m, p in sorted(st.last_prices.items())},
        orders=[o.model_dump() for o in sorted(st.orders.values(), key=lambda o: o.order_id)][-50:],
        trades=[
            {**t.model_dump(), "cross_town": False} for t in sorted(st.trades.values(), key=lambda t: t.tx_id)
        ][-30:]
        + [
            {**x.model_dump(), "cross_town": True} for x in sorted(st.xtrades.values(), key=lambda x: x.tx_id)
        ][-30:],
        board=[b.model_dump() for b in st.board[-15:]],
        other_towns=[
            {
                "town_id": t,
                "name": link.display_name or t,
                "state": link.state,
                "since_tick": link.since_tick,
                "views": {v: rv.model_dump() for v, rv in sorted(st.remote_views.get(t, {}).items())},
            }
            for t, link in sorted(st.links.items())
        ],
    )


def local_metrics(rt: TownRuntime) -> LocalMetrics:
    st = rt.engine.state
    holdings: Counter[str] = Counter()
    for aid in st.agents:
        holdings.update(st.items(holder("agent", aid)))
    nodes: Counter[str] = Counter()
    for n in st.nodes.values():
        nodes[n.resource] += st.qty(holder("node", n.id), n.resource)
    counts = rt.store.event_counts()
    return LocalMetrics(
        tick=st.tick,
        agents_active=sum(1 for a in st.agents.values() if a.identity.status == "active"),
        holdings=dict(sorted(holdings.items())),
        node_levels=dict(sorted(nodes.items())),
        events_by_type=counts,
        trades_committed=counts.get("trade.committed", 0),
        messages_sent=counts.get("communication.message_sent", 0),
        institutions_active=sum(1 for i in st.institutions.values() if i.status == "active"),
        rules_in_force=sum(1 for r in st.rules if r.active(st.tick)),
        cross_town={
            "trades_open": sum(
                1 for x in st.xtrades.values() if x.status in ("proposed", "received", "accepted")
            ),
            "trades_done": sum(1 for x in st.xtrades.values() if x.status == "done"),
            "trades_aborted": sum(1 for x in st.xtrades.values() if x.status == "aborted"),
            "migrations_done": sum(1 for m in st.migrations.values() if m.status == "done"),
            "envelopes_delivered": counts.get("network.envelope_delivered", 0),
        },
    )


def connectivity(rt: TownRuntime, observer: ObserverLinkView | None) -> Connectivity:
    """Online, partial, offline or standalone. The run itself does not depend on it (offline-first)."""
    links: dict[str, PeerLinkView] = {}
    if rt.net is not None:
        for t, link in rt.net.status().items():
            links[t] = PeerLinkView(
                state=link.state,
                remote_tick=link.remote_tick,
                pending=link.outbox,
                last_seen_s=link.last_seen_s,
                down_since_tick=link.down_since_tick,
            )
    states = [p.state == "connected" for p in links.values()]
    if observer is not None:
        states.append(observer.state == "connected")
    if not states:
        return Connectivity(mode="standalone")
    catching_up = rt.behind_peers()
    mode: Literal["online", "partial", "offline"] = (
        "online" if all(states) else "offline" if not any(states) else "partial"
    )
    since = None
    if mode == "offline":
        downs = [p.down_since_tick for p in links.values() if p.down_since_tick is not None]
        if observer is not None and observer.down_since_tick is not None:
            downs.append(observer.down_since_tick)
        since = max(downs) if downs else rt.tick
    return Connectivity(
        mode=mode,
        offline_since_tick=since,
        waiting=rt.waiting,
        catching_up=catching_up,
        peers=links,
        observer=observer,
    )


def status(
    rt: TownRuntime,
    *,
    seconds_since_tick: float | None,
    max_ticks: int | None,
    observer: ObserverLinkView | None = None,
) -> TownStatus:
    st = rt.engine.state
    cfg = rt.cfg
    tpd = cfg.simulation.ticks_per_day
    conn = connectivity(rt, observer)
    peers: dict[str, Any] = {t: p.state for t, p in conn.peers.items()}
    outbox = sum(p.pending for p in conn.peers.values())
    return TownStatus(
        simulation_id=rt.simulation_id or None,
        town_id=rt.town_id,
        state=rt.run_state,
        tick=rt.tick,
        round=rt.tick // cfg.simulation.ticks_per_round,
        agents_total=sum(1 for a in st.agents.values() if a.identity.status != "removed"),
        agents_active=sum(1 for a in st.agents.values() if a.identity.status == "active"),
        decisions_in_flight=len(rt.agent_runtime.in_flight()) if rt.agent_runtime else 0,
        peers=peers,
        mode=cfg.runtime.mode,
        display_name=cfg.town.display_name,
        day=clock.day(rt.tick, tpd),
        time_of_day=clock.time_of_day(rt.tick, tpd),
        season=rt.engine.season(),
        weather=st.weather,
        max_ticks=max_ticks if max_ticks is not None else cfg.simulation.max_ticks,
        seconds_since_tick=seconds_since_tick,
        outbox=outbox,
        connectivity=conn,
        agent_kind=cfg.population.agent_kind,
    )
