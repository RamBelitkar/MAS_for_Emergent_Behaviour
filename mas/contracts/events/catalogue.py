"""Event catalogue: event type -> payload model (README_EVENT_PROTOCOL §5).

Adding an event type means adding a row to the doc table and an entry in ``EVENT_TYPES``.
A test checks that both lists are identical.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from mas.contracts.actions import (
    ActionProposal,
    ActionType,
    Change,
    Channel,
    Charter,
    GovernanceEffect,
    GovernanceScope,
    RejectionReason,
    RuleSpec,
    VotingSpec,
)
from mas.contracts.agent import AgentIdentity, AgentStatus, ObservationPacket
from mas.contracts.base import FrozenContract, Items, NonNegInt, PosInt, Unit
from mas.contracts.ids import (
    AgentId,
    CheckpointId,
    CommitmentId,
    EnvelopeId,
    EventId,
    GovProposalId,
    InstitutionId,
    LocationId,
    MemoryId,
    MessageId,
    OrderId,
    ProposalId,
    RuleId,
    StructureId,
    TownId,
    TxId,
    UlidRef,
)


class Payload(FrozenContract):
    """Base for all event payloads."""


# ---------------------------------------------------------------- run / town
class RunStarted(Payload):
    manifest_hash: str
    config_hash: str
    code_commit: str
    config_hashes: dict[str, str] = Field(default_factory=dict)


class RunControl(Payload):
    reason: str | None = None


class TownStarted(Payload):
    runtime_version: str
    resumed_from: CheckpointId | None = None


class TownStopped(Payload):
    checkpoint_id: CheckpointId | None = None
    reason: str | None = None


class CheckpointSaved(Payload):
    checkpoint_id: CheckpointId
    tick: NonNegInt
    town_sequence: NonNegInt
    state_hash: str


class TickAdvanced(Payload):
    tick: NonNegInt
    round: NonNegInt


class SampledAgent(FrozenContract):
    name: str
    role: str
    status: str
    location: str
    health: float
    energy: float
    needs: dict[str, float] = Field(default_factory=dict)
    items: dict[str, int] = Field(default_factory=dict)
    model_profile_id: str


class SampledNode(FrozenContract):
    resource: str
    location: str
    level: int
    capacity: int


class SampledInstitution(FrozenContract):
    name: str
    kind: str
    status: str
    members: list[str] = Field(default_factory=list)
    treasury: dict[str, int] = Field(default_factory=dict)
    offices: dict[str, list[str]] = Field(default_factory=dict)


class SampledLocation(FrozenContract):
    kind: str
    x: float
    y: float


class StateSampled(Payload):
    """Objective state sample for the observer (README_OBSERVER_SYSTEM §7). Emitted every
    ``sample_every`` ticks, only while an observer link is attached; visibility ``observer``."""

    tick: NonNegInt
    agents: dict[str, SampledAgent] = Field(default_factory=dict)
    nodes: dict[str, SampledNode] = Field(default_factory=dict)
    institutions: dict[str, SampledInstitution] = Field(default_factory=dict)
    prices: dict[str, dict[str, int]] = Field(default_factory=dict)
    rules_in_force: NonNegInt = 0
    # first sample of a process only: the map, so the observer can draw the town
    locations: dict[str, SampledLocation] | None = None
    roads: list[tuple[str, str]] | None = None
    display_name: str | None = None


class TownStalled(Payload):
    seconds_since_tick: float
    pending_tasks: list[str] = Field(default_factory=list)


class ErrorLogged(Payload):
    component: str
    error_class: str
    message: str = Field(max_length=500)


# ---------------------------------------------------------------- world
class ActionAccepted(Payload):
    proposal_id: ProposalId
    action_type: ActionType
    changes: list[Change] = Field(default_factory=list)
    resolution_index: NonNegInt


class ActionPartial(Payload):
    proposal_id: ProposalId
    action_type: ActionType
    requested: dict[str, Any]
    applied: dict[str, Any]
    changes: list[Change] = Field(default_factory=list)
    resolution_index: NonNegInt


class ActionRejected(Payload):
    proposal_id: ProposalId
    action_type: ActionType | None = None
    reason: RejectionReason
    explanation: str | None = Field(default=None, max_length=200)
    resolution_index: NonNegInt | None = None


class ActionFailed(Payload):
    proposal_id: ProposalId
    action_type: ActionType
    cause: str


class ResourceChanged(Payload):
    holder_kind: Literal["agent", "node", "structure", "institution", "escrow", "transit", "market"]
    holder_id: str
    resource: str
    delta: int
    new_value: NonNegInt
    cause: str


class EnvironmentChanged(Payload):
    variable: Literal["weather", "season", "hazard", "time_of_day", "road"]
    old: str | None = None
    new: str


class RandomEventOccurred(Payload):
    kind: str
    affected_ids: list[str] = Field(default_factory=list)
    draw: float
    scheduled: bool = False


class AgentMoved(Payload):
    agent_id: AgentId
    from_location: LocationId
    to_location: LocationId
    ticks_taken: NonNegInt


class CompensationApplied(Payload):
    compensates: list[EventId] = Field(min_length=1)
    reason: str
    changes: list[Change] = Field(default_factory=list)


class StructureEvent(Payload):
    structure_id: StructureId
    structure_type: str
    location_id: LocationId
    durability: Unit


# ---------------------------------------------------------------- agent
class AgentSpawned(Payload):
    identity: AgentIdentity
    traits_hash: str


class AgentRemoved(Payload):
    reason: str


class ObservationReceived(Payload):
    observation_hash: str
    counts: dict[str, NonNegInt] = Field(default_factory=dict)
    packet: ObservationPacket | None = None  # only when events.log_observations == "full"


class DecisionProposed(Payload):
    proposal: ActionProposal
    model_profile_id: str
    prompt_template_version: str
    latency_ms: NonNegInt


class DecisionInvalid(Payload):
    error: str = Field(max_length=500)
    attempt: PosInt
    raw_output_hash: str


class DecisionDeferred(Payload):
    deferrals: PosInt
    model_profile_id: str


class DecisionLost(Payload):
    reason: str
    decision_started_tick: NonNegInt


class StateUpdated(Payload):
    changes: dict[str, Any]


class GoalEvent(Payload):
    goal_id: UlidRef
    description: str = Field(max_length=200)
    priority: Unit
    reason: str | None = Field(default=None, max_length=200)


class BeliefUpdated(Payload):
    belief_id: UlidRef
    proposition: str = Field(max_length=200)
    old_confidence: Unit | None = None
    new_confidence: Unit
    evidence_refs: list[str] = Field(default_factory=list)
    retracted: bool = False


class NeedChanged(Payload):
    need: str
    old: Unit
    new: Unit


class RoleChanged(Payload):
    added: list[str] = Field(default_factory=list)
    removed: list[str] = Field(default_factory=list)
    how: str


class StatusChanged(Payload):
    old: AgentStatus
    new: AgentStatus
    reason: str | None = None


class ModelChanged(Payload):
    old_profile_id: str
    new_profile_id: str
    reason: str


class MigratedOut(Payload):
    destination_town_id: TownId
    tx_id: TxId


class MigratedIn(Payload):
    origin_town_id: TownId
    tx_id: TxId


# ---------------------------------------------------------------- memory
class MemoryCreated(Payload):
    memory_id: MemoryId
    memory_type: Literal["episodic", "semantic", "social", "commitment", "reflection"]
    importance: Unit
    source_event_ids: list[EventId] = Field(default_factory=list)


class MemoryReflected(Payload):
    memory_id: MemoryId
    derived_from: list[MemoryId] = Field(min_length=1)


class MemoryForgotten(Payload):
    memory_id: MemoryId
    reason: Literal["low_score", "cap_exceeded"]


class MemoryRetrieved(Payload):
    memory_ids: list[MemoryId]
    decision_started_tick: NonNegInt


# ---------------------------------------------------------------- communication / commitments
class MessageSent(Payload):
    message_id: MessageId
    channel: Channel
    recipients: list[str] = Field(default_factory=list)
    text: str = Field(max_length=2000)
    reply_to: MessageId | None = None


class MessageDelivered(Payload):
    message_id: MessageId
    recipient: str
    delivery_tick: NonNegInt


class MessageRead(Payload):
    message_id: MessageId
    reader: AgentId


class MessageExpired(Payload):
    message_id: MessageId
    recipient: str


class CommitmentMade(Payload):
    commitment_id: CommitmentId
    from_agent: AgentId
    to_agent: AgentId
    description: str = Field(max_length=200)
    due_tick: NonNegInt
    terms: Items | None = None


class CommitmentResolved(Payload):
    commitment_id: CommitmentId
    reason: str | None = None


# ---------------------------------------------------------------- relationships
class RelationshipUpdated(Payload):
    agent_id: AgentId
    other_id: AgentId
    dimension: str
    old: float | None = None
    new: float
    cause_event_ids: list[EventId] = Field(default_factory=list)


class AssessmentUpdated(Payload):
    agent_id: AgentId
    other_id: AgentId
    trust: Unit | None = None
    liking: Unit | None = None
    note: str | None = Field(default=None, max_length=120)


class Acquainted(Payload):
    agent_id: AgentId
    other_id: AgentId
    how: Literal["co_located", "introduced", "group", "message", "trade"]


# ---------------------------------------------------------------- economy / trade
class ItemsProducedOrConsumed(Payload):
    agent_id: AgentId
    recipe_id: str | None = None
    items: Items


class OrderPlaced(Payload):
    order_id: OrderId
    market_id: LocationId
    agent_id: AgentId
    side: Literal["buy", "sell"]
    resource: str
    qty: PosInt
    price: PosInt


class OrderClosed(Payload):
    order_id: OrderId
    remaining_qty: NonNegInt = 0


class OrderFilled(Payload):
    order_id: OrderId
    counter_order_id: OrderId
    qty: PosInt
    price: PosInt


class TransferMade(Payload):
    from_kind: Literal["agent", "institution", "world"]
    from_id: str | None = None
    to_kind: Literal["agent", "institution", "world"]
    to_id: str | None = None
    items: Items
    kind: Literal["gift", "payment", "fee", "tax", "reward", "dues", "distribution", "aid"]


class TheftEvent(Payload):
    thief_id: AgentId
    victim_id: AgentId
    items: Items


class ItemSpoiled(Payload):
    holder_id: str
    resource: str
    qty: PosInt


class TradeProposalSent(Payload):
    """tx id = envelope.correlation_id; proposer = actor; recipient = subject."""

    offered: Items
    requested: Items
    expires_at_tick: NonNegInt
    cross_town: bool = False
    counter_to: TxId | None = None


class TradeResponse(Payload):
    reason: str | None = None


class Transfer(FrozenContract):
    from_id: str
    to_id: str
    items: Items


class TradeCommitted(Payload):
    transfers: list[Transfer] = Field(min_length=1)
    cross_town: bool = False


class TradeAborted(Payload):
    reason: str


# ---------------------------------------------------------------- institutions / governance
class InstitutionProposed(Payload):
    institution_id: InstitutionId
    name: str
    kind: str
    purpose: str
    scope: Literal["members", "town"]
    charter: Charter
    invitees: list[AgentId] = Field(default_factory=list)


class InstitutionFounded(Payload):
    institution_id: InstitutionId
    founders: list[AgentId] = Field(min_length=1)


class InstitutionDissolved(Payload):
    institution_id: InstitutionId
    reason: str
    distribution: list[Transfer] = Field(default_factory=list)


class MembershipChanged(Payload):
    institution_id: InstitutionId
    agent_id: AgentId


class InstitutionAmended(Payload):
    institution_id: InstitutionId
    charter: Charter
    proposal_id: GovProposalId | None = None


class InstitutionFlow(Payload):
    institution_id: InstitutionId
    agent_id: AgentId | None = None
    to_id: str | None = None
    items: Items
    authorised_by: GovProposalId | AgentId | None = None


class GovProposalCreated(Payload):
    proposal_id: GovProposalId
    scope: GovernanceScope
    kind: str
    text: str = Field(max_length=400)
    effect: GovernanceEffect
    voting: VotingSpec
    closes_at_tick: NonNegInt


class VoteCast(Payload):
    proposal_id: GovProposalId
    voter_id: AgentId
    choice: Literal["yes", "no", "abstain"] | None = None  # None in town copies of secret ballots


class ProposalDecided(Payload):
    proposal_id: GovProposalId
    result: Literal["passed", "failed", "no_quorum"]
    tally: dict[str, NonNegInt]
    note: str | None = Field(default=None, max_length=200)  # e.g. why a passed effect could not apply


class OfficeEvent(Payload):
    scope_id: InstitutionId | TownId
    office_id: str
    holder_id: AgentId


class RuleEvent(Payload):
    rule_id: RuleId
    proposal_id: GovProposalId | None = None
    rule: RuleSpec | None = None
    active_from_tick: NonNegInt | None = None


class SanctionApplied(Payload):
    rule_id: RuleId
    target_id: AgentId
    effect: dict[str, Any]


class ViolationAttempted(Payload):
    rule_id: RuleId
    agent_id: AgentId
    action_type: ActionType


# ---------------------------------------------------------------- network / sync
class PeerEvent(Payload):
    peer_town_id: TownId


class MessageRetried(Payload):
    envelope_id: EnvelopeId
    attempt: PosInt


class DuplicateDropped(Payload):
    idempotency_key: str
    from_town: TownId


class EnvelopeRejected(Payload):
    from_town: TownId | None = None
    reason: Literal["bad_signature", "unknown_peer", "wrong_simulation", "too_old", "malformed"]


class PartitionDetected(Payload):
    unreachable_towns: list[TownId] = Field(min_length=1)


class Reconciled(Payload):
    peer_town_id: TownId
    resent: NonNegInt
    received: NonNegInt


class RemoteViewUpdated(Payload):
    source_town_id: TownId
    view: Literal["profile", "prices", "rules", "news"]
    as_of_tick: NonNegInt


class EnvelopeDelivered(Payload):
    """An inbound cross-town envelope handed to the World Engine; replay re-feeds it."""

    envelope_id: EnvelopeId
    from_town: TownId
    kind: Literal["communication", "trade", "migration", "news"]
    idempotency_key: str
    sender_tick: NonNegInt
    body: dict[str, Any]


class RoundLagging(Payload):
    round: NonNegInt
    waited_s: float = Field(ge=0)
    lagging_towns: list[TownId] = Field(min_length=1)


# ---------------------------------------------------------------- model / observer / mitigation
class ModelCallCompleted(Payload):
    agent_id: AgentId | None = None
    profile_id: str
    provider: str
    model: str
    digest: str | None = None
    purpose: str
    prompt_tokens: NonNegInt
    completion_tokens: NonNegInt
    latency_ms: NonNegInt
    queue_wait_ms: NonNegInt = 0
    attempt: PosInt = 1
    success: bool
    error_class: str | None = None


class ModelProfileDescribed(Payload):
    """Recorded at run start for every profile in use (README_AGENT_MODEL_ROUTING §8)."""

    profile_id: str
    provider: str
    model: str
    endpoint: str | None = None
    digest: str | None = None
    quantization: str | None = None
    context_length: PosInt | None = None
    server_version: str | None = None
    available: bool = True
    error: str | None = Field(default=None, max_length=300)


class EndpointUnavailable(Payload):
    profile_id: str
    endpoint: str
    error: str


class PatternDetected(Payload):
    pattern_id: UlidRef
    detector: str
    detector_version: PosInt
    report: dict[str, Any]


class PredictionMade(Payload):
    target: str
    scope: dict[str, str]
    probability: Unit
    horizon_ticks: PosInt
    model_id: str
    top_features: dict[str, float] = Field(default_factory=dict)


class InterventionApplied(Payload):
    intervention_type: Literal[
        "information_injection",
        "diversity_exposure",
        "resource_relief",
        "rule_change",
        "transparency",
        "connectivity_change",
    ]
    policy_rule: str
    trigger: dict[str, Any]
    parameters: dict[str, Any] = Field(default_factory=dict)
    intervention_id: str | None = None
    effects: dict[str, Any] = Field(default_factory=dict)  # e.g. board message id, agents given aid


class InterventionRejected(Payload):
    intervention_id: str | None = None
    intervention_type: str
    policy_rule: str | None = None
    reason: Literal["not_allowed", "type_not_allowed", "not_implemented", "invalid", "not_applicable"]
    detail: str | None = Field(default=None, max_length=200)


# ---------------------------------------------------------------- the catalogue
EVENT_TYPES: dict[str, type[Payload]] = {
    # run / town
    "run.started": RunStarted,
    "run.paused": RunControl,
    "run.resumed": RunControl,
    "run.stopped": RunControl,
    "town.started": TownStarted,
    "town.stopped": TownStopped,
    "town.checkpoint_saved": CheckpointSaved,
    "town.tick_advanced": TickAdvanced,
    "town.stalled": TownStalled,
    "town.state_sampled": StateSampled,
    "town.error_logged": ErrorLogged,
    # world
    "world.action_accepted": ActionAccepted,
    "world.action_partial": ActionPartial,
    "world.action_rejected": ActionRejected,
    "world.action_failed": ActionFailed,
    "world.resource_changed": ResourceChanged,
    "world.environment_changed": EnvironmentChanged,
    "world.random_event_occurred": RandomEventOccurred,
    "world.agent_moved": AgentMoved,
    "world.compensation_applied": CompensationApplied,
    "world.structure_built": StructureEvent,
    "world.structure_damaged": StructureEvent,
    "world.structure_repaired": StructureEvent,
    # agent
    "agent.spawned": AgentSpawned,
    "agent.removed": AgentRemoved,
    "agent.observation_received": ObservationReceived,
    "agent.decision_proposed": DecisionProposed,
    "agent.decision_invalid": DecisionInvalid,
    "agent.decision_deferred": DecisionDeferred,
    "agent.decision_lost": DecisionLost,
    "agent.state_updated": StateUpdated,
    "agent.goal_created": GoalEvent,
    "agent.goal_completed": GoalEvent,
    "agent.goal_abandoned": GoalEvent,
    "agent.belief_updated": BeliefUpdated,
    "agent.need_changed": NeedChanged,
    "agent.role_changed": RoleChanged,
    "agent.status_changed": StatusChanged,
    "agent.model_changed": ModelChanged,
    "agent.migrated_out": MigratedOut,
    "agent.migrated_in": MigratedIn,
    # memory
    "memory.created": MemoryCreated,
    "memory.reflected": MemoryReflected,
    "memory.forgotten": MemoryForgotten,
    "memory.retrieved": MemoryRetrieved,
    # communication / commitments
    "communication.message_sent": MessageSent,
    "communication.message_delivered": MessageDelivered,
    "communication.message_read": MessageRead,
    "communication.message_expired": MessageExpired,
    "commitment.made": CommitmentMade,
    "commitment.fulfilled": CommitmentResolved,
    "commitment.broken": CommitmentResolved,
    # relationships
    "relationship.updated": RelationshipUpdated,
    "relationship.assessment_updated": AssessmentUpdated,
    "relationship.acquainted": Acquainted,
    # economy / trade
    "economy.item_produced": ItemsProducedOrConsumed,
    "economy.item_consumed": ItemsProducedOrConsumed,
    "economy.item_spoiled": ItemSpoiled,
    "economy.order_placed": OrderPlaced,
    "economy.order_cancelled": OrderClosed,
    "economy.order_expired": OrderClosed,
    "economy.order_filled": OrderFilled,
    "economy.transfer_made": TransferMade,
    "economy.theft_attempted": TheftEvent,
    "economy.theft_succeeded": TheftEvent,
    "economy.theft_detected": TheftEvent,
    "trade.proposal_sent": TradeProposalSent,
    "trade.proposal_accepted": TradeResponse,
    "trade.proposal_rejected": TradeResponse,
    "trade.proposal_expired": TradeResponse,
    "trade.committed": TradeCommitted,
    "trade.aborted": TradeAborted,
    # institutions / governance
    "institution.proposed": InstitutionProposed,
    "institution.founded": InstitutionFounded,
    "institution.dissolved": InstitutionDissolved,
    "institution.member_joined": MembershipChanged,
    "institution.member_left": MembershipChanged,
    "institution.member_expelled": MembershipChanged,
    "institution.amended": InstitutionAmended,
    "institution.contribution_made": InstitutionFlow,
    "institution.spending_made": InstitutionFlow,
    "governance.proposal_created": GovProposalCreated,
    "governance.vote_cast": VoteCast,
    "governance.proposal_decided": ProposalDecided,
    "governance.office_assigned": OfficeEvent,
    "governance.office_vacated": OfficeEvent,
    "governance.rule_enacted": RuleEvent,
    "governance.rule_repealed": RuleEvent,
    "governance.sanction_applied": SanctionApplied,
    "governance.violation_attempted": ViolationAttempted,
    # network / sync
    "network.peer_connected": PeerEvent,
    "network.peer_disconnected": PeerEvent,
    "network.message_retried": MessageRetried,
    "network.duplicate_dropped": DuplicateDropped,
    "network.envelope_rejected": EnvelopeRejected,
    "network.partition_detected": PartitionDetected,
    "network.reconciled": Reconciled,
    "network.envelope_delivered": EnvelopeDelivered,
    "sync.remote_view_updated": RemoteViewUpdated,
    "sync.round_lagging": RoundLagging,
    # model / observer / mitigation
    "model.call_completed": ModelCallCompleted,
    "model.endpoint_unavailable": EndpointUnavailable,
    "model.profile_described": ModelProfileDescribed,
    "observer.pattern_detected": PatternDetected,
    "observer.prediction_made": PredictionMade,
    "mitigation.intervention_applied": InterventionApplied,
    "mitigation.intervention_rejected": InterventionRejected,
}

CURRENT_SCHEMA_VERSION: dict[str, int] = dict.fromkeys(EVENT_TYPES, 1)
"""Current payload schema version per event type (bump on breaking change, add an upgrader)."""
