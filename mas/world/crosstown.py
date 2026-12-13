"""Cross-town effects inside one town's world (README_STATE_SYNCHRONIZATION, M6).

The World Engine never talks to the network. It *asks* for envelopes to be sent by appending
:class:`CrossTownOut` records to ``engine.outbound`` (the town runtime writes them to the
outbox in the same transaction as the events of the tick), and it *receives* validated,
de-duplicated envelope bodies through :func:`receive`. Every handler is idempotent by
``(tx_id, step)``: a step that does not fit the transaction's current status is ignored.

Items that leave a town are destroyed with cause ``export``; items that arrive are created with
cause ``import`` into ``transit:<tx>`` and handed over after ``cross_town_transport_ticks``.
Across all towns, imports equal exports once every envelope has been processed.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import ValidationError

from mas.contracts.actions import (
    ActionProposal,
    CommunicationParams,
    MigrateParams,
    RejectionReason,
    TradeProposeParams,
    TxRefParams,
)
from mas.contracts.agent import AgentBundle
from mas.contracts.base import Contract
from mas.contracts.events.catalogue import (
    MessageSent,
    MigratedIn,
    MigratedOut,
    ModelChanged,
    RemoteViewUpdated,
    StatusChanged,
    TradeAborted,
    TradeCommitted,
    TradeProposalSent,
    TradeResponse,
    Transfer,
)
from mas.contracts.events.emitted import agent_actor, agent_subject
from mas.contracts.net import (
    CommunicationBody,
    CrossTownIn,
    CrossTownOut,
    MigrationBody,
    NewsBody,
    ReliableKind,
    TradeBody,
)
from mas.world.engine import Reject, Result, WorldEngine
from mas.world.state import (
    AgentState,
    BoardPost,
    InboxEntry,
    LinkState,
    MigrationState,
    RemoteView,
    XTradeState,
    holder,
)

R = RejectionReason
_AGENT_TOWN = re.compile(r"^agent-(.+)-\d{3,}$")
CROSS_CHANNELS = ("cross_town_direct", "cross_town_board")


# ---------------------------------------------------------------- links
def town_of(e: WorldEngine, agent_id: str) -> str | None:
    """The town an agent lives in, as far as this town knows."""
    a = e.state.agents.get(agent_id)
    if a is not None and a.identity.status != "removed":
        return e.town_id
    if agent_id in e.state.directory:
        return e.state.directory[agent_id]
    m = _AGENT_TOWN.match(agent_id)
    return m.group(1) if m else None


def road_closed_after(e: WorldEngine) -> int:
    return e.cfg.network.road_closed_after if e.cfg.network is not None else 20


def reachable(e: WorldEngine, town: str) -> bool:
    """Requests to a town are accepted while its link is up or down for less than the grace period."""
    link = e.state.links.get(town)
    if link is None:
        return False
    return link.state == "connected" or e.state.tick - link.since_tick < road_closed_after(e)


def set_link(e: WorldEngine, town: str, connected: bool, tick: int) -> None:
    """Record a link change; called by the town runtime when it logs ``network.peer_*``."""
    old = e.state.links.get(town)
    if old is not None and (old.state == "connected") == connected:
        return
    e.state.links[town] = LinkState(
        state="connected" if connected else "disconnected",
        since_tick=tick,
        display_name=old.display_name if old else None,
    )
    if connected:
        profile_news(e, town)


def describe_towns(e: WorldEngine) -> list[str]:
    """What agents know about other towns: the road, and news with its age."""
    out: list[str] = []
    st = e.state
    for town, link in sorted(st.links.items()):
        name = link.display_name or town
        if link.state == "connected":
            road = "the road is open"
        elif st.tick - link.since_tick >= road_closed_after(e):
            road = "the road is closed"
        else:
            road = "no word from there lately"
        line = f"{name} ({town}): {road}."
        prices = st.remote_views.get(town, {}).get("prices")
        if prices is not None:
            line += f" Prices there, heard {st.tick - prices.received_tick} ticks ago: {prices.text}"
        out.append(line[:300])
    return out


def _send(e: WorldEngine, to_town: str, kind: ReliableKind, key: str, body: Contract) -> None:
    e.outbound.append(
        CrossTownOut(to_town=to_town, kind=kind, idempotency_key=key, body=body.model_dump(mode="json"))
    )


def _require_reachable(e: WorldEngine, town: str | None) -> str:
    if town is None or town == e.town_id:
        raise Reject(R.TARGET_UNAVAILABLE, "no such agent or town elsewhere")
    if not reachable(e, town):
        raise Reject(R.CROSS_TOWN_UNREACHABLE, f"the road to {town} is closed")
    return town


# ---------------------------------------------------------------- messages
def send_message(e: WorldEngine, p: ActionProposal, params: CommunicationParams) -> Result:
    st = e.state
    cc = e.cfg.communication
    agent = st.agents[p.agent_id]
    if params.channel not in cc.channels:
        raise Reject(R.NOT_PERMITTED, f"channel {params.channel} is not enabled")
    if len(params.text) > cc.max_chars:
        raise Reject(R.INVALID_PARAMETERS, f"message longer than {cc.max_chars} characters")
    recent = [t for t in agent.sent_ticks if t > st.tick - cc.rate_per_agent.per_ticks]
    if len(recent) >= cc.rate_per_agent.count:
        raise Reject(R.RATE_LIMITED, "too many messages recently")

    by_town: dict[str, list[str]] = {}
    if params.channel == "cross_town_direct":
        if len(params.recipients) > cc.max_recipients:
            raise Reject(R.INVALID_PARAMETERS, f"at most {cc.max_recipients} recipients")
        for r in sorted(set(params.recipients)):
            town = _require_reachable(e, town_of(e, r))
            by_town.setdefault(town, []).append(r)
    else:
        towns = sorted(set(params.recipients)) or sorted(t for t in st.links if reachable(e, t))
        if not towns:
            raise Reject(R.CROSS_TOWN_UNREACHABLE, "no road to another town is open")
        for t in towns:
            by_town[_require_reachable(e, t)] = []

    message_id = e.new_id("msg")
    agent.sent_ticks = [*recent, st.tick]
    for town, recipients in sorted(by_town.items()):
        _send(
            e,
            town,
            "communication",
            f"{message_id}:{town}",
            CommunicationBody(
                message_id=message_id,
                channel=params.channel,  # type: ignore[arg-type]
                sender=p.agent_id,
                recipients=recipients,
                text=params.text,
                reply_to=params.reply_to,
            ),
        )
    e.emit(
        "communication.message_sent",
        MessageSent(
            message_id=message_id,
            channel=params.channel,
            recipients=[r for rs in by_town.values() for r in rs] or sorted(by_town),
            text=params.text,
            reply_to=params.reply_to,
        ),
        actor=agent_actor(p.agent_id),
        visibility="private" if params.channel == "cross_town_direct" else "public",
    )
    return Result()


def _receive_message(e: WorldEngine, item: CrossTownIn, body: CommunicationBody) -> None:
    st = e.state
    cc = e.cfg.communication
    st.directory[body.sender] = item.from_town
    if body.channel == "cross_town_board":
        name = st.links[item.from_town].display_name if item.from_town in st.links else None
        st.board.append(
            BoardPost(
                message_id=body.message_id,
                sender=body.sender,
                text=f"(from {name or item.from_town}) {body.text}"[:2000],
                tick=st.tick,
            )
        )
        del st.board[:-50]
        return
    for r in body.recipients:
        a = st.agents.get(r)
        if a is None or a.identity.status != "active":
            continue
        if any(m.message_id == body.message_id for m in a.inbox):
            continue
        a.inbox.append(
            InboxEntry(
                message_id=body.message_id,
                sender=body.sender,
                channel=body.channel,
                text=body.text,
                deliver_tick=st.tick,
                expires_tick=st.tick + cc.inbox_ttl_ticks,
            )
        )


# ---------------------------------------------------------------- news
def _receive_news(e: WorldEngine, item: CrossTownIn, body: NewsBody) -> None:
    st = e.state
    views = st.remote_views.setdefault(item.from_town, {})
    old = views.get(body.view)
    if old is not None and old.as_of_tick > body.as_of_tick:
        return  # older than what we have
    views[body.view] = RemoteView(
        text=body.text, data=body.data, as_of_tick=body.as_of_tick, received_tick=st.tick
    )
    if body.view == "profile" and isinstance(body.data.get("display_name"), str):
        link = st.links.get(item.from_town)
        if link is not None:
            link.display_name = body.data["display_name"][:40]
    if body.view == "news" and body.text:
        name = st.links[item.from_town].display_name if item.from_town in st.links else None
        st.board.append(
            BoardPost(
                message_id=e.new_id("msg"),
                sender=item.from_town,
                text=f"News from {name or item.from_town}: {body.text}"[:2000],
                tick=st.tick,
            )
        )
        del st.board[:-50]
    e.emit(
        "sync.remote_view_updated",
        RemoteViewUpdated(source_town_id=item.from_town, view=body.view, as_of_tick=body.as_of_tick),
    )


# ---------------------------------------------------------------- trades
def is_remote_target(e: WorldEngine, agent_id: str) -> bool:
    a = e.state.agents.get(agent_id)
    return (a is None or a.identity.status == "removed") and town_of(e, agent_id) not in (None, e.town_id)


def propose_trade(e: WorldEngine, p: ActionProposal, params: TradeProposeParams) -> Result:
    st = e.state
    town = _require_reachable(e, town_of(e, params.to))
    if not params.offer and not params.request:
        raise Reject(R.INVALID_PARAMETERS, "a trade needs an offer or a request")
    unknown = sorted(r for r in {**params.offer, **params.request} if r not in e.resources)
    if unknown:
        raise Reject(R.INVALID_PARAMETERS, f"unknown resource {unknown[0]}")
    if params.counter_to is not None:
        raise Reject(R.INVALID_PARAMETERS, "counter-offers are not possible across towns")
    if not e.ledger.has(holder("agent", p.agent_id), params.offer):
        raise Reject(R.INSUFFICIENT_RESOURCES, "you lack what you offer")
    sync = e.cfg.sync.trade
    tx_id = e.new_id("tx")
    if params.offer:
        e.ledger.move(holder("agent", p.agent_id), holder("escrow", tx_id), params.offer)
    st.xtrades[tx_id] = XTradeState(
        tx_id=tx_id,
        role="initiator",
        peer_town=town,
        from_agent=p.agent_id,
        to_agent=params.to,
        offer=dict(params.offer),
        request=dict(params.request),
        status="proposed",
        expires_at_tick=st.tick + sync.accept_timeout_ticks,
    )
    ttl = min(params.expires_in, sync.propose_ttl)
    e.emit(
        "trade.proposal_sent",
        TradeProposalSent(
            offered=params.offer, requested=params.request, expires_at_tick=st.tick + ttl, cross_town=True
        ),
        actor=agent_actor(p.agent_id),
        subject=agent_subject(params.to),
        correlation_id=tx_id,
    )
    _trade_msg(e, st.xtrades[tx_id], "propose", expires_at_tick=st.tick + ttl)
    return Result()


def _trade_msg(e: WorldEngine, x: XTradeState, step: str, **extra: Any) -> None:
    _send(
        e,
        x.peer_town,
        "trade",
        f"{x.tx_id}:{step}",
        TradeBody(
            tx_id=x.tx_id,
            step=step,  # type: ignore[arg-type]
            from_agent=x.from_agent,
            to_agent=x.to_agent,
            offer=x.offer if step in ("propose", "commit") else {},
            request=x.request if step in ("propose", "commit_ack") else {},
            **extra,
        ),
    )


def _release(e: WorldEngine, x: XTradeState, owner: str) -> None:
    escrow = holder("escrow", x.tx_id)
    left = e.state.items(escrow)
    if left:
        e.ledger.move(escrow, holder("agent", owner), left)


def accept_trade(e: WorldEngine, p: ActionProposal, params: TxRefParams) -> Result:
    x = e.state.xtrades[params.tx_id]
    if x.role != "responder" or x.to_agent != p.agent_id:
        raise Reject(R.TARGET_UNAVAILABLE, "the proposal is not addressed to you")
    if x.status != "received":
        raise Reject(R.TARGET_UNAVAILABLE, f"the proposal is {x.status}")
    if e.state.tick > x.expires_at_tick:
        raise Reject(R.EXPIRED, "the proposal has expired")
    if not e.ledger.has(holder("agent", p.agent_id), x.request):
        raise Reject(R.INSUFFICIENT_RESOURCES, "you lack what is requested")
    if x.request:
        e.ledger.move(holder("agent", p.agent_id), holder("escrow", x.tx_id), x.request)
    x.status = "accepted"
    e.emit(
        "trade.proposal_accepted",
        TradeResponse(),
        actor=agent_actor(p.agent_id),
        subject=agent_subject(x.from_agent),
        correlation_id=x.tx_id,
    )
    _trade_msg(e, x, "accept")
    return Result()


def reject_trade(e: WorldEngine, p: ActionProposal, params: TxRefParams) -> Result:
    x = e.state.xtrades[params.tx_id]
    if x.role != "responder" or x.to_agent != p.agent_id:
        raise Reject(R.TARGET_UNAVAILABLE, "the proposal is not addressed to you")
    if x.status != "received":
        raise Reject(R.TARGET_UNAVAILABLE, f"the proposal is {x.status}")
    x.status = "aborted"
    x.reason = "rejected"
    e.emit(
        "trade.proposal_rejected",
        TradeResponse(),
        actor=agent_actor(p.agent_id),
        subject=agent_subject(x.from_agent),
        correlation_id=x.tx_id,
    )
    _trade_msg(e, x, "reject", reason="rejected")
    return Result()


def cancel_trade(e: WorldEngine, p: ActionProposal, params: TxRefParams) -> Result:
    x = e.state.xtrades[params.tx_id]
    if x.role != "initiator" or x.from_agent != p.agent_id:
        raise Reject(R.NOT_PERMITTED, "only the proposer can cancel")
    if x.status != "proposed":
        raise Reject(R.TARGET_UNAVAILABLE, f"the proposal is {x.status}")
    _abort_initiator(e, x, "cancelled", actor=p.agent_id)
    return Result()


def _abort_initiator(e: WorldEngine, x: XTradeState, reason: str, actor: str | None = None) -> None:
    _release(e, x, x.from_agent)
    x.status = "aborted"
    x.reason = reason
    e.emit(
        "trade.aborted",
        TradeAborted(reason=reason),
        actor=agent_actor(actor) if actor else agent_actor(x.from_agent),
        correlation_id=x.tx_id,
    )
    _trade_msg(e, x, "abort", reason=reason)


def _transfers(x: XTradeState) -> list[Transfer]:
    out = []
    if x.offer:
        out.append(Transfer(from_id=x.from_agent, to_id=x.to_agent, items=x.offer))
    if x.request:
        out.append(Transfer(from_id=x.to_agent, to_id=x.from_agent, items=x.request))
    return out


def _committed(e: WorldEngine, x: XTradeState) -> None:
    e.emit(
        "trade.committed",
        TradeCommitted(transfers=_transfers(x), cross_town=True),
        correlation_id=x.tx_id,
    )


def _import(e: WorldEngine, x: XTradeState, items: dict[str, int]) -> None:
    if items:
        e.ledger.create(holder("transit", x.tx_id), items, "import")
    x.incoming = dict(items)
    x.deliver_at_tick = e.state.tick + e.cfg.economy.cross_town_transport_ticks


def _receive_trade(e: WorldEngine, item: CrossTownIn, b: TradeBody) -> None:
    st = e.state
    x = st.xtrades.get(b.tx_id)
    if b.step == "propose":
        if x is not None:
            return  # duplicate, or an abort overtook the proposal
        st.directory[b.from_agent] = item.from_town
        target = st.agents.get(b.to_agent)
        bad = sorted(r for r in {**b.offer, **b.request} if r not in e.resources)
        x = XTradeState(
            tx_id=b.tx_id,
            role="responder",
            peer_town=item.from_town,
            from_agent=b.from_agent,
            to_agent=b.to_agent,
            offer=dict(b.offer),
            request=dict(b.request),
            status="received",
            expires_at_tick=st.tick + e.cfg.sync.trade.propose_ttl,
        )
        st.xtrades[b.tx_id] = x
        if target is None or target.identity.status != "active" or bad:
            x.status = "aborted"
            x.reason = "unknown resource" if bad else "recipient unavailable"
            _trade_msg(e, x, "reject", reason=x.reason)
            return
        e.emit(
            "trade.proposal_sent",
            TradeProposalSent(
                offered=b.offer, requested=b.request, expires_at_tick=x.expires_at_tick, cross_town=True
            ),
            actor=agent_actor(b.from_agent),
            subject=agent_subject(b.to_agent),
            correlation_id=b.tx_id,
        )
        return
    if b.step == "abort":
        if x is None:  # abort overtook the proposal: remember, so a late proposal is ignored
            st.xtrades[b.tx_id] = XTradeState(
                tx_id=b.tx_id,
                role="responder",
                peer_town=item.from_town,
                from_agent=b.from_agent,
                to_agent=b.to_agent,
                offer={},
                request={},
                status="aborted",
                expires_at_tick=st.tick,
                reason=b.reason,
            )
            return
        if x.role != "responder" or x.status not in ("received", "accepted"):
            return
        if x.status == "accepted":
            _release(e, x, x.to_agent)
        x.status = "aborted"
        x.reason = b.reason
        e.emit("trade.aborted", TradeAborted(reason=b.reason or "aborted"), correlation_id=x.tx_id)
        return
    if x is None:
        return
    if b.step == "commit" and x.role == "responder" and x.status == "accepted":
        escrow = holder("escrow", x.tx_id)
        if x.request:
            e.ledger.destroy(escrow, x.request, "export")
        _import(e, x, x.offer)
        x.status = "committed"
        e.emit(
            "trade.committed",
            TradeCommitted(transfers=_transfers(x), cross_town=True),
            correlation_id=x.tx_id,
        )
        _trade_msg(e, x, "commit_ack")
    elif b.step == "accept" and x.role == "initiator" and x.status == "proposed":
        escrow = holder("escrow", x.tx_id)
        if x.offer:
            e.ledger.destroy(escrow, x.offer, "export")
        x.status = "committed"
        e.emit(
            "trade.proposal_accepted",
            TradeResponse(),
            actor=agent_actor(x.to_agent),
            subject=agent_subject(x.from_agent),
            correlation_id=x.tx_id,
        )
        e.emit(
            "trade.committed",
            TradeCommitted(transfers=_transfers(x), cross_town=True),
            correlation_id=x.tx_id,
        )
        _trade_msg(e, x, "commit")
    elif (
        b.step == "commit_ack"
        and x.role == "initiator"
        and x.status == "committed"
        and x.deliver_at_tick is None
    ):
        _import(e, x, x.request)
    elif b.step == "reject" and x.role == "initiator" and x.status == "proposed":
        _release(e, x, x.from_agent)
        x.status = "aborted"
        x.reason = b.reason or "rejected"
        e.emit(
            "trade.proposal_rejected",
            TradeResponse(reason=b.reason),
            actor=agent_actor(x.to_agent),
            subject=agent_subject(x.from_agent),
            correlation_id=x.tx_id,
        )


def _advance_trades(e: WorldEngine, tick: int) -> None:
    st = e.state
    for tx_id in sorted(st.xtrades):
        x = st.xtrades[tx_id]
        if x.role == "initiator" and x.status == "proposed" and tick > x.expires_at_tick:
            _abort_initiator(e, x, "timeout")
        elif x.role == "responder" and x.status == "received" and tick > x.expires_at_tick:
            x.status = "aborted"
            x.reason = "expired"
            e.emit(
                "trade.proposal_expired",
                TradeResponse(reason="expired"),
                subject=agent_subject(x.to_agent),
                correlation_id=x.tx_id,
            )
            _trade_msg(e, x, "reject", reason="expired")
        elif x.status == "committed" and x.deliver_at_tick is not None and tick >= x.deliver_at_tick:
            receiver = x.from_agent if x.role == "initiator" else x.to_agent
            a = st.agents.get(receiver)
            if a is None or a.identity.status == "removed":
                continue  # held in transit until the receiver is back
            transit = holder("transit", x.tx_id)
            left = st.items(transit)
            if left:
                e.ledger.move(transit, holder("agent", receiver), left)
            x.status = "done"


# ---------------------------------------------------------------- migration
def request_migration(e: WorldEngine, p: ActionProposal, params: MigrateParams) -> Result:
    st = e.state
    if not e.cfg.sync.migration.enabled:
        raise Reject(R.NOT_PERMITTED, "leaving the town is not possible in this run")
    town = params.town_id
    if town == e.town_id:
        raise Reject(R.INVALID_PARAMETERS, "you already live here")
    if town not in st.links or not reachable(e, town):
        raise Reject(R.CROSS_TOWN_UNREACHABLE, f"the road to {town} is closed")
    agent = st.agents[p.agent_id]
    if any(
        x.status in ("proposed", "received", "accepted") and p.agent_id in (x.from_agent, x.to_agent)
        for x in st.xtrades.values()
    ) or any(t.status == "open" and p.agent_id in (t.from_agent, t.to_agent) for t in st.trades.values()):
        raise Reject(R.NOT_PERMITTED, "settle your open trades first")
    tx_id = e.new_id("tx")
    st.migrations[tx_id] = MigrationState(
        tx_id=tx_id,
        role="origin",
        agent_id=p.agent_id,
        peer_town=town,
        status="offered",
        expires_at_tick=st.tick + e.cfg.sync.trade.accept_timeout_ticks,
    )
    agent.identity.status = "migrating"
    e.emit(
        "agent.status_changed",
        StatusChanged(old="active", new="migrating", reason=f"leaving for {town}"),
        subject=agent_subject(p.agent_id),
    )
    _send(
        e,
        town,
        "migration",
        f"{tx_id}:offer",
        MigrationBody(
            tx_id=tx_id,
            step="offer",
            agent_id=p.agent_id,
            model_profile_id=agent.identity.model_profile_id,
            display_name=agent.identity.display_name,
            carried=st.items(holder("agent", p.agent_id)),
        ),
    )
    return Result()


def _migration_msg(e: WorldEngine, m: MigrationState, step: str, **extra: Any) -> None:
    _send(
        e,
        m.peer_town,
        "migration",
        f"{m.tx_id}:{step}",
        MigrationBody(tx_id=m.tx_id, step=step, agent_id=m.agent_id, **extra),  # type: ignore[arg-type]
    )


def _stay(e: WorldEngine, m: MigrationState, reason: str) -> None:
    m.status = "refused"
    a = e.state.agents.get(m.agent_id)
    if a is not None and a.identity.status == "migrating":
        a.identity.status = "active"
        e.emit(
            "agent.status_changed",
            StatusChanged(old="migrating", new="active", reason=reason),
            subject=agent_subject(m.agent_id),
        )


def _arrival_location(e: WorldEngine) -> str:
    locs = e.cfg.world_template.locations
    for kind in ("gate", "public", "residential"):
        for loc in locs:
            if loc.kind == kind:
                return loc.id
    return locs[0].id


def _receive_migration(e: WorldEngine, item: CrossTownIn, b: MigrationBody) -> None:
    st = e.state
    m = st.migrations.get(b.tx_id)
    pol = e.cfg.sync.migration
    if b.step == "offer":
        if m is not None:
            return
        m = MigrationState(
            tx_id=b.tx_id,
            role="destination",
            agent_id=b.agent_id,
            peer_town=item.from_town,
            status="accepted",
            expires_at_tick=st.tick,
        )
        st.migrations[b.tx_id] = m
        arrived = sum(1 for x in st.migrations.values() if x.role == "destination" and x.status != "refused")
        here = st.agents.get(b.agent_id)
        reason = None
        if not pol.enabled:
            reason = "this town does not take newcomers"
        elif arrived > pol.capacity:
            reason = "this town is full"
        elif here is not None and here.identity.status != "removed":
            reason = "already here"
        elif (
            b.model_profile_id not in e.cfg.model_profiles
            and pol.model_policy == "reject"
            and e.cfg.population.agent_kind == "llm"
        ):
            reason = "model not available here"
        if reason is not None:
            m.status = "refused"
            _migration_msg(e, m, "reject", reason=reason)
            return
        _migration_msg(e, m, "accept")
        return
    if m is None:
        return
    if b.step == "accept" and m.role == "origin":
        if m.status == "refused":  # timed out here before the answer came: tell them
            _migration_msg(e, m, "abort", reason="timeout")
            return
        if m.status != "offered":
            return
        _depart(e, m)
    elif b.step in ("reject", "abort") and m.role == "origin" and m.status == "offered":
        _stay(e, m, b.reason or "refused")
    elif b.step == "abort" and m.role == "destination" and m.status == "accepted":
        m.status = "refused"
    elif b.step == "commit" and m.role == "destination" and m.status == "accepted" and b.bundle is not None:
        _arrive(e, m, b.bundle)
    elif b.step == "done" and m.role == "origin" and m.status == "committed":
        m.status = "done"


def _depart(e: WorldEngine, m: MigrationState) -> None:
    st = e.state
    a = st.agents[m.agent_id]
    carried = st.items(holder("agent", m.agent_id))
    if carried:
        e.ledger.destroy(holder("agent", m.agent_id), carried, "export")
    bundle = None
    if e.simulation_id is not None:
        bundle = AgentBundle(
            simulation_id=e.simulation_id,
            identity=a.identity.model_copy(update={"status": "active"}),
            traits=a.traits,
            skills={k: round(min(1.0, max(0.0, v)), 6) for k, v in sorted(a.skills.items())},
            carried_items=carried,
            relationship_summary=[],
            origin_town_id=e.town_id,
            tx_id=m.tx_id,
        )
    a.identity.status = "removed"
    a.activity = None
    a.inbox = []
    m.status = "committed"
    e.emit(
        "agent.migrated_out",
        MigratedOut(destination_town_id=m.peer_town, tx_id=m.tx_id),
        subject=agent_subject(m.agent_id),
    )
    _migration_msg(e, m, "commit", bundle=bundle, carried=carried)


def _arrive(e: WorldEngine, m: MigrationState, bundle: AgentBundle) -> None:
    st = e.state
    aid = bundle.identity.agent_id
    old = st.agents.get(aid)
    loc = _arrival_location(e)
    profile = bundle.identity.model_profile_id
    if profile not in e.cfg.model_profiles and e.cfg.population.agent_kind == "llm":
        local = sorted(
            a.identity.model_profile_id for a in st.agents.values() if a.identity.status == "active"
        )
        mapped = max(sorted(set(local)), key=local.count) if local else sorted(e.cfg.model_profiles)[0]
        e.emit(
            "agent.model_changed",
            ModelChanged(
                old_profile_id=profile, new_profile_id=mapped, reason="model not served in this town"
            ),
            subject=agent_subject(aid),
            visibility="observer",
        )
        profile = mapped
    st.agents[aid] = AgentState(
        identity=bundle.identity.model_copy(
            update={"status": "active", "town_id": e.town_id, "model_profile_id": profile}
        ),
        traits=bundle.traits,
        skills=dict(bundle.skills),
        location=loc,
        known_nodes=old.known_nodes if old else [],
        known_recipes=old.known_recipes if old else [],
    )
    st.directory.pop(aid, None)
    if bundle.carried_items:
        e.ledger.create(holder("agent", aid), dict(bundle.carried_items), "import")
    m.status = "done"
    e.arrivals.append(bundle)
    e.emit(
        "agent.migrated_in",
        MigratedIn(origin_town_id=m.peer_town, tx_id=m.tx_id),
        subject=agent_subject(aid),
    )
    _migration_msg(e, m, "done")


def _advance_migrations(e: WorldEngine, tick: int) -> None:
    for tx_id in sorted(e.state.migrations):
        m = e.state.migrations[tx_id]
        if m.role == "origin" and m.status == "offered" and tick > m.expires_at_tick:
            _stay(e, m, "no answer")


# ---------------------------------------------------------------- public news
def _news(e: WorldEngine, view: str, key: str, text: str, data: dict[str, Any], towns: list[str]) -> None:
    for t in towns:
        _send(
            e,
            t,
            "news",
            key,
            NewsBody(news_id=key, view=view, text=text[:400], data=data, as_of_tick=e.state.tick),  # type: ignore[arg-type]
        )


def profile_news(e: WorldEngine, town: str) -> None:
    st = e.state
    active = sum(1 for a in st.agents.values() if a.identity.status == "active")
    groups = sum(1 for i in st.institutions.values() if i.status == "active")
    data = {
        "display_name": e.cfg.town.display_name,
        "population": active,
        "markets": list(e.markets),
        "groups": groups,
    }
    markets = ", ".join(e.markets) or "none"
    text = f"{e.cfg.town.display_name}: {active} people, {groups} groups, markets: {markets}."
    _news(e, "profile", f"profile:{st.tick}:{town}", text, data, [town])


def _price_news(e: WorldEngine, tick: int) -> None:
    st = e.state
    towns = sorted(st.links)
    every = e.cfg.sync.price_news_every
    if not towns or tick % every != 0:
        return
    prices: dict[str, list[int]] = {}
    for market in sorted(st.last_prices):
        for res, price in sorted(st.last_prices[market].items()):
            prices.setdefault(res, []).append(price)
    if not prices:
        return
    last = {r: min(ps) for r, ps in sorted(prices.items())}
    text = ", ".join(f"{r} {p}" for r, p in last.items()) + " coins"
    _news(e, "prices", f"prices:{tick}", text, {"last_price": last}, towns)


def publish(e: WorldEngine, events: list[Any]) -> None:
    """Send this tick's public events named in ``distributed.public_news`` to every linked town."""
    from mas.contracts.vocabulary import agent_text
    from mas.world import rules as rules_mod

    st = e.state
    towns = sorted(st.links)
    wanted = set(e.cfg.distributed.public_news)
    if not towns:
        return
    for i, em in enumerate(events):
        if em.event_type not in wanted or em.visibility not in ("public", "town"):
            continue
        text: str | None = None
        if em.event_type == "institution.founded":
            inst = st.institutions.get(em.payload.institution_id)
            if inst is not None:
                text = f"a group called {inst.name} was founded ({inst.kind})."
        elif em.event_type == "governance.rule_enacted":
            rule = next((r for r in st.rules if r.rule_id == em.payload.rule_id), None)
            if rule is not None:
                text = "a new rule: " + agent_text(rules_mod.describe(st, rule))
        elif em.event_type == "economy.order_filled":
            continue  # prices travel as the periodic price view
        else:
            text = em.event_type.replace(".", ": ").replace("_", " ") + "."
        if text:
            _news(e, "news", f"news:{st.tick}:{i}", text, {"event_type": em.event_type}, towns)


# ---------------------------------------------------------------- entry points
def advance(e: WorldEngine, tick: int) -> None:
    _advance_trades(e, tick)
    _advance_migrations(e, tick)
    _price_news(e, tick)


BODIES: dict[str, type[Contract]] = {
    "communication": CommunicationBody,
    "news": NewsBody,
    "trade": TradeBody,
    "migration": MigrationBody,
}


def receive(e: WorldEngine, item: CrossTownIn) -> bool:
    """Apply one inbound body. Returns False if it was malformed (nothing changed)."""
    try:
        body = BODIES[item.kind].model_validate(item.body)
    except ValidationError:
        return False
    if isinstance(body, CommunicationBody):
        _receive_message(e, item, body)
    elif isinstance(body, NewsBody):
        _receive_news(e, item, body)
    elif isinstance(body, TradeBody):
        _receive_trade(e, item, body)
    elif isinstance(body, MigrationBody):
        _receive_migration(e, item, body)
    e.ledger.take_changes()
    return True
