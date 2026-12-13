"""Town-to-town contracts (README_PEER_TO_PEER_NETWORK §3, README_STATE_SYNCHRONIZATION §4-5).

* :class:`NetEnvelope` — what travels on a link, signed over its canonical JSON.
* ``*Body`` — the body of each envelope kind.
* :class:`CrossTownOut` — a request the World Engine makes to another town; the town runtime
  writes it to the outbox in the same transaction as the event that caused it.
* :class:`CrossTownIn` — a validated, de-duplicated envelope body handed to the World Engine.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from mas.contracts.agent import AgentBundle
from mas.contracts.base import Contract, FrozenContract, Items, NonNegInt
from mas.contracts.ids import AgentId, EnvelopeId, MessageId, SimulationId, TownId, TxId

PROTOCOL_VERSION = 1

EnvelopeKind = Literal[
    "communication", "trade", "migration", "news", "heartbeat", "ack", "sync_request", "sync_response"
]
ReliableKind = Literal["communication", "trade", "migration", "news"]
RELIABLE_KINDS: frozenset[str] = frozenset({"communication", "trade", "migration", "news"})


class NetEnvelope(FrozenContract):
    envelope_id: EnvelopeId
    protocol_version: int = PROTOCOL_VERSION
    simulation_id: SimulationId
    from_town: TownId
    to_town: TownId
    kind: EnvelopeKind
    idempotency_key: str = Field(min_length=1, max_length=120)
    sender_tick: NonNegInt
    lamport: NonNegInt
    link_seq: NonNegInt = 0  # 0 for link-control kinds (heartbeat, ack, sync_*)
    body: dict[str, Any] = Field(default_factory=dict)
    sent_at: datetime | None = None
    signature: str = ""


# ---------------------------------------------------------------- bodies
class CommunicationBody(Contract):
    message_id: MessageId
    channel: Literal["cross_town_direct", "cross_town_board"]
    sender: AgentId
    recipients: list[AgentId] = Field(default_factory=list)  # empty for board posts
    text: str = Field(min_length=1, max_length=2000)
    reply_to: MessageId | None = None


class NewsBody(Contract):
    news_id: str = Field(min_length=1, max_length=120)
    view: Literal["profile", "prices", "rules", "news"]
    text: str = Field(max_length=400)
    data: dict[str, Any] = Field(default_factory=dict)
    as_of_tick: NonNegInt


TradeStep = Literal["propose", "accept", "reject", "commit", "commit_ack", "abort"]


class TradeBody(Contract):
    tx_id: TxId
    step: TradeStep
    from_agent: AgentId
    to_agent: AgentId
    offer: Items = Field(default_factory=dict)
    request: Items = Field(default_factory=dict)
    expires_at_tick: NonNegInt | None = None  # propose: in the initiator's ticks
    reason: str | None = Field(default=None, max_length=200)


MigrationStep = Literal["offer", "accept", "reject", "abort", "commit", "done"]


class MigrationBody(Contract):
    tx_id: TxId
    step: MigrationStep
    agent_id: AgentId
    model_profile_id: str | None = None
    display_name: str | None = None
    carried: Items = Field(default_factory=dict)
    bundle: AgentBundle | None = None  # commit only
    reason: str | None = Field(default=None, max_length=200)


class HeartbeatBody(Contract):
    tick: NonNegInt
    round: NonNegInt
    run_state: str
    outbox_size: NonNegInt = 0
    display_name: str | None = None


class AckBody(Contract):
    envelope_id: EnvelopeId
    idempotency_key: str


class SyncRequestBody(Contract):
    last_link_seq_received: NonNegInt


class SyncResponseBody(Contract):
    resent: NonNegInt


class Hello(Contract):
    """First frame on a new link: proves the dialler holds the key listed for ``town_id``."""

    town_id: TownId
    simulation_id: SimulationId
    nonce: str = Field(min_length=8, max_length=64)
    signature: str = ""


# ---------------------------------------------------------------- world <-> town
class CrossTownOut(FrozenContract):
    to_town: TownId
    kind: ReliableKind
    idempotency_key: str = Field(min_length=1, max_length=120)
    body: dict[str, Any]


class CrossTownIn(FrozenContract):
    from_town: TownId
    kind: ReliableKind
    idempotency_key: str = Field(min_length=1, max_length=120)
    envelope_id: EnvelopeId
    sender_tick: NonNegInt
    body: dict[str, Any]


class LinkStatus(Contract):
    town_id: TownId
    state: Literal["connected", "disconnected", "unknown"]
    since_tick: NonNegInt = 0
    remote_tick: NonNegInt | None = None
    outbox: NonNegInt = 0
    last_seen_s: float | None = Field(default=None, ge=0)  # seconds since the last frame from the peer
    down_since_tick: NonNegInt | None = None  # this town's tick when the link went down
