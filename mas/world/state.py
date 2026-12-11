"""Objective world state of one town (README_WORLD_ENGINE, README_DATABASE §3).

The whole state is one pydantic document of JSON types. It is written by ``mas.world`` only,
saved after every tick together with that tick's events, and hashed for checkpoints.

All items (resources in inventories, node levels, escrow, market reservations) live in one
table, ``holdings``, keyed by holder (``"agent:<id>"``, ``"node:<id>"``, ``"escrow:<tx>"``,
``"market:<order>"``). Every change goes through :class:`Ledger`, which keeps the
conservation invariant checkable: per resource, the total held equals everything created
minus everything destroyed, by cause.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import Field

from mas.contracts.actions import Change
from mas.contracts.agent import AgentIdentity, Traits
from mas.contracts.base import Contract

HolderKind = Literal["agent", "node", "structure", "institution", "escrow", "transit", "market"]

NEED_NAMES = ("food", "rest", "safety", "belonging", "knowledge", "status")


def holder(kind: HolderKind, ident: str) -> str:
    return f"{kind}:{ident}"


def split_holder(key: str) -> tuple[HolderKind, str]:
    kind, _, ident = key.partition(":")
    return kind, ident  # type: ignore[return-value]


class Activity(Contract):
    """A multi-tick action in progress; its effect is applied at ``until_tick``."""

    kind: Literal["travel", "craft", "build", "rest", "busy"]
    proposal_id: str
    started_tick: int
    until_tick: int
    data: dict[str, Any] = Field(default_factory=dict)


class InboxEntry(Contract):
    message_id: str
    sender: str
    channel: str
    text: str
    deliver_tick: int
    expires_tick: int
    delivered: bool = False


class OutcomeNote(Contract):
    proposal_id: str
    result: str
    reason: str | None = None


class AgentState(Contract):
    identity: AgentIdentity
    traits: Traits
    skills: dict[str, float] = Field(default_factory=dict)
    location: str
    activity: Activity | None = None
    energy: float = 1.0
    health: float = 1.0
    needs: dict[str, float] = Field(default_factory=lambda: dict.fromkeys(NEED_NAMES, 0.0))
    starving_ticks: int = 0
    known_nodes: list[str] = Field(default_factory=list)
    known_recipes: list[str] = Field(default_factory=list)
    inbox: list[InboxEntry] = Field(default_factory=list)
    outcomes: list[OutcomeNote] = Field(default_factory=list)
    sent_ticks: list[int] = Field(default_factory=list)
    last_social_tick: int = 0


class NodeState(Contract):
    id: str
    location: str
    resource: str
    capacity: int
    base: float
    per_season: dict[str, float] = Field(default_factory=dict)
    skill: str | None = None
    regen_acc: float = 0.0
    reported_level: int = 0


class StructureState(Contract):
    id: str
    type: str
    location: str
    owner: str
    durability: float = 1.0
    built_tick: int


class TradeState(Contract):
    tx_id: str
    from_agent: str
    to_agent: str
    offer: dict[str, int]
    request: dict[str, int]
    expires_at_tick: int
    status: Literal["open", "committed", "rejected", "cancelled", "expired"] = "open"


class OrderState(Contract):
    order_id: str
    market_id: str
    agent_id: str
    side: Literal["buy", "sell"]
    resource: str
    qty: int
    price: int
    placed_tick: int
    seq: int


class CommitmentState(Contract):
    commitment_id: str
    from_agent: str
    to_agent: str
    description: str
    due_tick: int
    terms: dict[str, int] | None = None
    status: Literal["open", "fulfilled", "broken"] = "open"


class BoardPost(Contract):
    message_id: str
    sender: str
    text: str
    tick: int


class Shock(Contract):
    kind: str
    until_tick: int
    effect: dict[str, float] = Field(default_factory=dict)


class WorldRule(Contract):
    """A rule (README_WORLD_ENGINE §6). ``scope_id`` None: applies to everyone in the town (world
    rules, or rules of a town-scope institution are stored with ``reach="town"``)."""

    rule_id: str
    action_type: str | None = None
    location: str | None = None
    resource: str | None = None
    kind: str = "forbid"  # forbid | fee | tax | require | limit | reward
    text: str = ""
    source: str = "world"  # "world" | "governance:<gprop id>"
    scope_id: str | None = None  # enacting institution
    reach: Literal["town", "members"] = "town"
    effect_resource: str | None = None  # resource of a fee, tax or reward
    amount: int | None = None
    percent: float | None = None
    to: str | None = None  # institution receiving fees/taxes, paying rewards, or required membership
    period_ticks: int | None = None
    active_from_tick: int = 0
    active_until_tick: int | None = None

    def active(self, tick: int) -> bool:
        return self.active_from_tick <= tick and (
            self.active_until_tick is None or tick < self.active_until_tick
        )


class MemberState(Contract):
    role: Literal["founder", "member"] = "member"
    joined_tick: int
    contributed: int = 0  # units contributed in total (dissolution shares)
    dues_arrears: int = 0  # dues periods not paid


class OfficeHolder(Contract):
    agent_id: str
    since_tick: int
    until_tick: int | None = None


class InstitutionState(Contract):
    institution_id: str
    name: str
    kind: str
    purpose: str
    scope: Literal["members", "town"] = "members"
    charter: dict[str, Any]  # a mas.contracts.actions.Charter dumped to JSON
    proposer: str
    founders: list[str] = Field(default_factory=list)
    members: dict[str, MemberState] = Field(default_factory=dict)
    invitees: list[str] = Field(default_factory=list)
    applicants: list[str] = Field(default_factory=list)
    offices: dict[str, OfficeHolder] = Field(default_factory=dict)
    status: Literal["forming", "active", "dissolved"] = "forming"
    proposed_tick: int
    founded_tick: int | None = None
    closed_tick: int | None = None
    last_dues_tick: int | None = None


class GovProposalState(Contract):
    proposal_id: str
    institution_id: str
    author: str
    kind: str
    text: str
    effect: dict[str, Any]
    method: str
    quorum: float
    ballot: Literal["open", "secret"] = "open"
    eligible: list[str]
    votes: dict[str, str] = Field(default_factory=dict)
    opened_tick: int
    closes_at_tick: int
    status: Literal["open", "passed", "failed", "no_quorum"] = "open"


class RelationRecord(Contract):
    """Objective interaction record of one agent with another, from the first one's side
    (README_RELATIONSHIPS §3). Written only by the engine, from events."""

    first_met_tick: int
    last_interaction_tick: int
    interactions: int = 0
    messages_sent: int = 0
    messages_received: int = 0
    trades_completed: int = 0
    trades_rejected: int = 0
    gifts_given: int = 0
    gifts_received: int = 0
    promises_kept_by_other: int = 0
    promises_broken_by_other: int = 0
    harm_received: int = 0
    votes_aligned: int = 0
    votes_opposed: int = 0


class LinkState(Contract):
    """The town's view of its link to another town (set from the net node's status, logged)."""

    state: Literal["connected", "disconnected"]
    since_tick: int
    display_name: str | None = None


class XTradeState(Contract):
    """One side of a cross-town trade (README_STATE_SYNCHRONIZATION §4)."""

    tx_id: str
    role: Literal["initiator", "responder"]
    peer_town: str
    from_agent: str
    to_agent: str
    offer: dict[str, int]
    request: dict[str, int]
    status: Literal["proposed", "received", "accepted", "committed", "done", "aborted"]
    expires_at_tick: int  # initiator: accept timeout; responder: time to answer
    incoming: dict[str, int] = Field(default_factory=dict)  # imported items waiting in transit
    deliver_at_tick: int | None = None
    reason: str | None = None


class MigrationState(Contract):
    tx_id: str
    role: Literal["origin", "destination"]
    agent_id: str
    peer_town: str
    status: Literal["offered", "accepted", "committed", "done", "refused"]
    expires_at_tick: int


class RemoteView(Contract):
    text: str
    data: dict[str, Any] = Field(default_factory=dict)
    as_of_tick: int
    received_tick: int


class WorldState(Contract):
    town_id: str
    tick: int = 0
    weather: str = "clear"
    hazard: str | None = None
    id_counter: int = 0
    order_seq: int = 0
    holdings: dict[str, dict[str, int]] = Field(default_factory=dict)
    created: dict[str, dict[str, int]] = Field(default_factory=dict)  # resource -> cause -> qty
    destroyed: dict[str, dict[str, int]] = Field(default_factory=dict)
    agents: dict[str, AgentState] = Field(default_factory=dict)
    nodes: dict[str, NodeState] = Field(default_factory=dict)
    structures: dict[str, StructureState] = Field(default_factory=dict)
    trades: dict[str, TradeState] = Field(default_factory=dict)
    orders: dict[str, OrderState] = Field(default_factory=dict)
    last_prices: dict[str, dict[str, int]] = Field(default_factory=dict)  # market -> resource -> price
    commitments: dict[str, CommitmentState] = Field(default_factory=dict)
    board: list[BoardPost] = Field(default_factory=list)
    shocks: list[Shock] = Field(default_factory=list)
    rules: list[WorldRule] = Field(default_factory=list)
    institutions: dict[str, InstitutionState] = Field(default_factory=dict)
    gov_proposals: dict[str, GovProposalState] = Field(default_factory=dict)
    relations: dict[str, dict[str, RelationRecord]] = Field(default_factory=dict)
    rule_usage: dict[str, dict[str, list[int]]] = Field(default_factory=dict)  # rule -> agent -> ticks
    # cross-town (M6)
    links: dict[str, LinkState] = Field(default_factory=dict)
    xtrades: dict[str, XTradeState] = Field(default_factory=dict)
    migrations: dict[str, MigrationState] = Field(default_factory=dict)
    remote_views: dict[str, dict[str, RemoteView]] = Field(default_factory=dict)  # town -> view
    directory: dict[str, str] = Field(default_factory=dict)  # remote agent -> town it was last heard from

    # ------------------------------------------------------------------ helpers
    def qty(self, key: str, resource: str) -> int:
        return self.holdings.get(key, {}).get(resource, 0)

    def items(self, key: str) -> dict[str, int]:
        return {r: q for r, q in sorted(self.holdings.get(key, {}).items()) if q > 0}

    def total(self, resource: str) -> int:
        return sum(h.get(resource, 0) for h in self.holdings.values())

    def carried(self, agent_id: str) -> int:
        return sum(q for r, q in self.holdings.get(holder("agent", agent_id), {}).items() if r != "coins")

    def to_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))

    def state_hash(self) -> str:
        return "sha256:" + hashlib.sha256(self.to_json().encode()).hexdigest()

    @classmethod
    def from_json(cls, text: str) -> WorldState:
        return cls.model_validate_json(text)


class InsufficientItems(Exception):
    """Raised by the ledger when a holder does not have what is moved or destroyed."""


class Ledger:
    """The only way items change. Records :class:`Change` rows for the current action."""

    def __init__(self, state: WorldState) -> None:
        self.state = state
        self.changes: list[Change] = []

    def _set(self, key: str, resource: str, new: int) -> None:
        old = self.state.qty(key, resource)
        if new < 0:
            raise InsufficientItems(f"{key} has {old} {resource}, needs {old - new}")
        bucket = self.state.holdings.setdefault(key, {})
        if new == 0:
            bucket.pop(resource, None)
        else:
            bucket[resource] = new
        kind, ident = split_holder(key)
        self.changes.append(Change(holder_kind=kind, holder_id=ident, field=resource, old=old, new=new))

    def has(self, key: str, items: dict[str, int]) -> bool:
        return all(self.state.qty(key, r) >= q for r, q in items.items())

    def move(self, src: str, dst: str, items: dict[str, int]) -> None:
        if not self.has(src, items):
            raise InsufficientItems(f"{src} lacks {items}")
        for r, q in sorted(items.items()):
            if q:
                self._set(src, r, self.state.qty(src, r) - q)
                self._set(dst, r, self.state.qty(dst, r) + q)

    def create(self, dst: str, items: dict[str, int], cause: str) -> None:
        for r, q in sorted(items.items()):
            if q:
                self._set(dst, r, self.state.qty(dst, r) + q)
                by_cause = self.state.created.setdefault(r, {})
                by_cause[cause] = by_cause.get(cause, 0) + q

    def destroy(self, src: str, items: dict[str, int], cause: str) -> None:
        if not self.has(src, items):
            raise InsufficientItems(f"{src} lacks {items}")
        for r, q in sorted(items.items()):
            if q:
                self._set(src, r, self.state.qty(src, r) - q)
                by_cause = self.state.destroyed.setdefault(r, {})
                by_cause[cause] = by_cause.get(cause, 0) + q

    def take_changes(self) -> list[Change]:
        out, self.changes = self.changes, []
        return out
