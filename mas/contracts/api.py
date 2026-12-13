"""Messages of the town service's local API (README_TOWN_RUNTIME §6, M5).

The desktop app's TypeScript types are generated from these models (JSON Schema export).
Only local, descriptive state: no observer metrics or detector output (README_TOWN_DASHBOARD §6).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from mas.contracts.base import Contract, NonNegInt
from mas.contracts.ids import SimulationId, TownId

RunState = Literal["created", "running", "paused", "stopping", "stopped", "failed"]


class ModelHealth(Contract):
    ok: bool
    median_latency_ms: NonNegInt | None = None
    invalid_output_rate: float | None = Field(default=None, ge=0, le=1)


class PeerLinkView(Contract):
    """One peer link as the town sees it (README_FAULT_TOLERANCE §8)."""

    state: Literal["connected", "disconnected", "unknown"]
    remote_tick: NonNegInt | None = None
    pending: NonNegInt = 0  # envelopes to this peer waiting for an ack (sent on reconnect)
    last_seen_s: float | None = Field(default=None, ge=0)
    down_since_tick: NonNegInt | None = None


class ObserverLinkView(Contract):
    """The town's outgoing event push to the observer."""

    state: Literal["connected", "disconnected"]
    delivered_seq: NonNegInt = 0  # highest town_sequence the observer acknowledged
    behind: NonNegInt = 0  # committed events the observer has not acknowledged yet
    last_contact_s: float | None = Field(default=None, ge=0)
    down_since_tick: NonNegInt | None = None


class Connectivity(Contract):
    """Whether the town is talking to the others. The town runs the same in every mode."""

    mode: Literal["standalone", "online", "partial", "offline"]
    offline_since_tick: NonNegInt | None = None  # all links down since this tick
    waiting: Literal["start_gate", "round_barrier"] | None = None  # the clock is waiting for peers
    catching_up: bool = False  # behind connected peers: running without clock pacing
    peers: dict[TownId, PeerLinkView] = Field(default_factory=dict)
    observer: ObserverLinkView | None = None


class TownStatus(Contract):
    simulation_id: SimulationId | None = None
    town_id: TownId
    state: RunState
    tick: NonNegInt
    round: NonNegInt
    agents_total: NonNegInt
    agents_active: NonNegInt
    decisions_in_flight: NonNegInt = 0
    models: dict[str, ModelHealth] = Field(default_factory=dict)
    peers: dict[TownId, Literal["connected", "disconnected", "unknown"]] = Field(default_factory=dict)
    mode: Literal["research", "debug"] = "research"
    display_name: str | None = None
    day: NonNegInt | None = None
    time_of_day: str | None = None
    season: str | None = None
    weather: str | None = None
    max_ticks: NonNegInt | None = None
    seconds_since_tick: float | None = None
    outbox: NonNegInt = 0
    agent_kind: str | None = None
    connectivity: Connectivity | None = None


class AgentSummary(Contract):
    agent_id: str
    name: str
    role: str
    status: str
    location: str
    activity: str | None = None
    energy: float
    health: float
    needs: dict[str, float]
    inventory: dict[str, int]
    model_profile_id: str


class AgentDetail(AgentSummary):
    traits: dict[str, Any] = Field(default_factory=dict)
    skills: dict[str, float] = Field(default_factory=dict)
    relationships: list[dict[str, Any]] = Field(default_factory=list)  # top records by interactions
    recent_outcomes: list[dict[str, Any]] = Field(default_factory=list)
    recent_decisions: list[dict[str, Any]] = Field(default_factory=list)  # tick, action, intent summary
    goals: list[str] = Field(default_factory=list)  # LLM agents only
    plan: list[str] = Field(default_factory=list)
    beliefs: list[str] = Field(default_factory=list)
    memories: list[str] = Field(default_factory=list)
    groups: list[str] = Field(default_factory=list)


class LocationView(Contract):
    location_id: str
    kind: str
    x: float
    y: float


class NodeView(Contract):
    node_id: str
    location: str
    resource: str
    level: NonNegInt
    capacity: NonNegInt


class InstitutionView(Contract):
    institution_id: str
    name: str
    kind: str
    status: str
    members: list[str]
    treasury: dict[str, int]
    offices: dict[str, list[str]] = Field(default_factory=dict)


class WorldView(Contract):
    tick: NonNegInt
    locations: list[LocationView]
    edges: list[tuple[str, str, int]]
    nodes: list[NodeView]
    structures: list[dict[str, Any]] = Field(default_factory=list)
    institutions: list[InstitutionView] = Field(default_factory=list)
    proposals: list[dict[str, Any]] = Field(default_factory=list)
    rules: list[dict[str, Any]] = Field(default_factory=list)
    last_prices: dict[str, dict[str, int]] = Field(default_factory=dict)
    orders: list[dict[str, Any]] = Field(default_factory=list)
    trades: list[dict[str, Any]] = Field(default_factory=list)
    board: list[dict[str, Any]] = Field(default_factory=list)
    other_towns: list[dict[str, Any]] = Field(default_factory=list)


class LocalMetrics(Contract):
    """Simple counts for the town dashboard. Deliberately no inequality, concentration or detector
    output: those are observer-side (README_TOWN_DASHBOARD §6)."""

    tick: NonNegInt
    agents_active: NonNegInt
    holdings: dict[str, int]  # resource -> total held by agents
    node_levels: dict[str, int]  # resource -> total left at resource spots
    events_by_type: dict[str, int]
    trades_committed: NonNegInt
    messages_sent: NonNegInt
    institutions_active: NonNegInt
    rules_in_force: NonNegInt
    cross_town: dict[str, int] = Field(default_factory=dict)


class InteractionPoint(Contract):
    """One window of resident-to-resident interactions (README_TOWN_DASHBOARD §3.1)."""

    tick: NonNegInt  # first tick of the window
    interactions: NonNegInt
    per_resident_per_day: float = Field(ge=0)
    # the same over the last ROLLING windows (2 days), the smoothed line on the town screen
    rolling_per_resident_per_day: float = Field(default=0, ge=0)
    by_kind: dict[str, int]
    cross_town: NonNegInt = 0
    active_residents: NonNegInt = 0


class ResidentInteractions(Contract):
    agent_id: str
    name: str
    last_window: NonNegInt  # interactions in the last completed window
    total: NonNegInt
    partners: NonNegInt  # distinct residents interacted with so far
    status: str


class InteractionSeries(Contract):
    window_ticks: NonNegInt
    tick: NonNegInt
    points: list[InteractionPoint]
    residents: list[ResidentInteractions]


class EventsPage(Contract):
    events: list[dict[str, Any]]
    next_after_seq: NonNegInt
    last_seq: NonNegInt


class ControlCommand(Contract):
    action: Literal["start", "pause", "resume", "stop"]
    reason: str | None = Field(default=None, max_length=200)


class StreamMessage(Contract):
    """One message on the ``/stream`` WebSocket."""

    kind: Literal["event", "delta", "status"]
    tick: NonNegInt
    data: dict[str, Any]
