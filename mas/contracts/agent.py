"""Agent-side contracts: identity, observation packet, model response, memory.

Sources: README_AGENT_ROLES_AND_WORKING §3, README_AGENT_LIFECYCLE §3-4,
README_AGENT_MEMORY §3, README_RELATIONSHIPS §4.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints, create_model, model_validator

from mas.contracts.actions import ActionRequest, ActionType, Channel, OutcomeResult, RejectionReason
from mas.contracts.base import Contract, IntentSummary, Items, NonNegInt, PosInt, Unit
from mas.contracts.ids import (
    AgentId,
    BeliefId,
    EventId,
    GoalId,
    GovProposalId,
    InstitutionId,
    LocationId,
    MemoryId,
    MessageId,
    NodeId,
    ProposalId,
    RuleId,
    SimulationId,
    TownId,
    TxId,
    UlidRef,
    VectorId,
)

AgentStatus = Literal[
    "active", "resting", "travelling", "migrating", "unavailable", "incapacitated", "removed"
]


class AgentIdentity(Contract):
    agent_id: AgentId
    town_id: TownId
    display_name: str = Field(min_length=1, max_length=40)
    role_ids: list[str] = Field(min_length=1)
    model_profile_id: str
    status: AgentStatus = "active"
    created_at_tick: NonNegInt = 0


class Needs(Contract):
    food: Unit = 0.0
    rest: Unit = 0.0
    safety: Unit = 0.0
    belonging: Unit = 0.0
    knowledge: Unit = 0.0
    status: Unit = 0.0


class Traits(Contract):
    """Stable personality parameters (README_AGENT_PERSONALITY §3).

    All optional: experiments may use a subset.
    """

    openness: Unit | None = None
    conscientiousness: Unit | None = None
    extraversion: Unit | None = None
    agreeableness: Unit | None = None
    neuroticism: Unit | None = None
    risk_tolerance: Unit | None = None
    time_preference: Unit | None = None
    honesty_prior: Unit | None = None


# ---------------------------------------------------------------- observation packet
class SelfView(Contract):
    location: LocationId
    energy: Unit
    health: Unit
    inventory: dict[str, NonNegInt] = Field(default_factory=dict)
    needs: dict[str, Unit] = Field(default_factory=dict)


class NearbyAgent(Contract):
    agent_id: AgentId
    name: str
    activity: str | None = None


class VisibleResource(Contract):
    node_id: NodeId
    resource: str
    level: Literal["plenty", "some", "low", "empty"]


class InboxItem(Contract):
    message_id: MessageId
    sender: AgentId = Field(alias="from")
    text: str
    channel: Channel


class OutcomeView(Contract):
    proposal_id: ProposalId
    result: OutcomeResult
    reason: RejectionReason | None = None


class RuleView(Contract):
    rule_id: RuleId
    text: str


class GroupView(Contract):
    """An organisation in the agent's town as the agent can see it (README_INSTITUTIONS §3).

    Everyone sees name, purpose, how to join and the member count; members also see members,
    offices, treasury and applicants. ``you`` is the agent's own standing in the group.
    """

    group_id: InstitutionId
    name: str
    kind: str
    purpose: str
    scope: Literal["members", "town"] = "members"
    status: Literal["forming", "active"]
    membership: Literal["open", "invite", "vote"]
    decision_rule: str
    founders: list[AgentId] = Field(default_factory=list)
    founders_needed: NonNegInt = 0
    member_count: NonNegInt = 0
    you: Literal["founder", "member", "invited", "applicant"] | None = None
    members: list[AgentId] = Field(default_factory=list)
    applicants: list[AgentId] = Field(default_factory=list)
    offices: dict[str, AgentId | None] = Field(default_factory=dict)
    your_offices: list[str] = Field(default_factory=list)
    treasury: Items = Field(default_factory=dict)
    dues: Items | None = None


class ProposalView(Contract):
    """An open collective decision the agent may vote on, or authored (README_GOVERNANCE §3)."""

    proposal_id: GovProposalId
    group_id: InstitutionId
    author: AgentId
    kind: str
    text: str
    effect: dict[str, Any] = Field(default_factory=dict)
    method: str
    closes_at_tick: NonNegInt
    can_vote: bool = True
    your_vote: Literal["yes", "no", "abstain"] | None = None
    tally: dict[str, NonNegInt] | None = None  # None for secret ballots


class TradeOfferView(Contract):
    """A bilateral trade proposal addressed to this agent and still open."""

    tx_id: TxId
    sender: AgentId = Field(alias="from")
    offer: Items
    request: Items
    expires_at_tick: NonNegInt


class MarketQuote(Contract):
    """Best bid/ask and last price for one resource; only for agents at the market."""

    market_id: LocationId
    resource: str
    best_bid: PosInt | None = None
    best_ask: PosInt | None = None
    last_price: PosInt | None = None


class ObservationPacket(Contract):
    """The partial view an agent gets at the start of a decision cycle."""

    tick: NonNegInt
    time_of_day: Literal["morning", "midday", "afternoon", "evening", "night"]
    season: Literal["spring", "summer", "autumn", "winter"]
    self_view: SelfView = Field(alias="self")
    nearby_agents: list[NearbyAgent] = Field(default_factory=list)
    visible_resources: list[VisibleResource] = Field(default_factory=list)
    inbox: list[InboxItem] = Field(default_factory=list)
    outcomes: list[OutcomeView] = Field(default_factory=list)
    recent_public_events: list[str] = Field(default_factory=list)
    rules_in_force: list[RuleView] = Field(default_factory=list)
    open_trades: list[TradeOfferView] = Field(default_factory=list)
    market_quotes: list[MarketQuote] = Field(default_factory=list)
    groups: list[GroupView] = Field(default_factory=list)
    open_proposals: list[ProposalView] = Field(default_factory=list)
    relationship_record: list[str] = Field(default_factory=list)
    other_towns: list[str] = Field(default_factory=list)  # roads to other towns, news with its age (M6)
    permitted_actions: list[ActionType] = Field(min_length=1)

    def evidence_ids(self) -> set[str]:
        """IDs an agent may cite as evidence from this observation."""
        ids: set[str] = {m.message_id for m in self.inbox}
        ids |= {o.proposal_id for o in self.outcomes}
        ids |= {r.rule_id for r in self.rules_in_force}
        ids |= {t.tx_id for t in self.open_trades}
        ids |= {g.proposal_id for g in self.open_proposals}
        return ids


# ---------------------------------------------------------------- model response
EvidenceRef = Annotated[str, StringConstraints(pattern=r"^[a-z]+-[0-9A-Z]{26}$")]


class BeliefUpdate(Contract):
    op: Literal["upsert", "retract"]
    proposition: str = Field(min_length=1, max_length=200)
    confidence: Unit
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)


class GoalUpdate(Contract):
    op: Literal["create", "reprioritise", "complete", "abandon"]
    goal_id: GoalId | None = None
    description: str | None = Field(default=None, max_length=200)
    priority: Unit | None = None
    reason: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _fields_for_op(self) -> GoalUpdate:
        if self.op == "create":
            if self.description is None or self.priority is None:
                raise ValueError("create needs description and priority")
            if self.goal_id is not None:
                raise ValueError("create must not carry a goal_id (the runtime assigns it)")
        elif self.goal_id is None:
            raise ValueError(f"{self.op} needs goal_id")
        return self


class RelationshipAssessment(Contract):
    """An agent's own view of another agent (subjective layer, README_RELATIONSHIPS §4)."""

    agent_id: AgentId
    trust: Unit | None = None
    liking: Unit | None = None
    note: str | None = Field(default=None, max_length=120)


class Plan(Contract):
    goal_id: GoalId | None = None
    steps: list[Annotated[str, StringConstraints(min_length=1, max_length=120)]] = Field(
        min_length=1, max_length=5
    )


class Decision(Contract):
    type: Literal["act", "wait"]
    action: ActionRequest | None = None
    intent_summary: IntentSummary

    @model_validator(mode="after")
    def _action_iff_act(self) -> Decision:
        if (self.type == "act") != (self.action is not None):
            raise ValueError("decision type 'act' requires an action; 'wait' must not have one")
        return self


MemoryType = Literal["episodic", "semantic", "social", "commitment", "reflection"]


class MemoryCandidate(Contract):
    summary: str = Field(min_length=1, max_length=300)
    type: Literal["episodic", "semantic", "social"]
    importance_hint: Unit = 0.5
    entities: list[str] = Field(default_factory=list)


class ModelResponse(Contract):
    """Structured output of one decision cycle in single-call mode (README_AGENT_LIFECYCLE §4)."""

    belief_updates: list[BeliefUpdate] = Field(default_factory=list)
    goal_updates: list[GoalUpdate] = Field(default_factory=list)
    relationship_assessments: list[RelationshipAssessment] = Field(default_factory=list)
    plan: Plan | None = None
    decision: Decision
    memory_candidates: list[MemoryCandidate] = Field(default_factory=list, max_length=5)

    def cited_evidence(self) -> set[str]:
        return {ref for b in self.belief_updates for ref in b.evidence_refs}


def response_model_for(permitted: Sequence[ActionType]) -> type[ModelResponse]:
    """A ModelResponse subclass whose action_type accepts only ``permitted`` actions.

    Used to give the model a JSON schema containing only the actions this agent may take.
    """
    if not permitted:
        raise ValueError("permitted actions must not be empty")
    allowed = tuple(sorted({a.value for a in permitted}))
    allowed_literal: Any = Literal.__getitem__(allowed)  # Literal["move", "wait", ...] built at runtime
    restricted_action = create_model(
        "RestrictedActionRequest",
        __base__=ActionRequest,
        action_type=(allowed_literal, ...),
    )
    restricted_decision = create_model(
        "RestrictedDecision",
        __base__=Decision,
        action=(restricted_action | None, None),
    )
    return create_model(
        "RestrictedModelResponse",
        __base__=ModelResponse,
        decision=(restricted_decision, ...),
    )


# ---------------------------------------------------------------- memory
MemorySource = Annotated[
    str,
    StringConstraints(
        pattern=r"^(own_experience|public_board|reflection|told_by:agent-town-[a-z0-9-]+-\d{3,})$"
    ),
]


class MemoryRecord(Contract):
    memory_id: MemoryId
    agent_id: AgentId
    type: MemoryType
    tick: NonNegInt
    summary: str = Field(min_length=1, max_length=300)
    entities: list[str] = Field(default_factory=list)
    importance: Unit
    confidence: Unit
    source_event_ids: list[EventId] = Field(default_factory=list)
    source: MemorySource
    embedding_ref: VectorId | None = None
    last_accessed_tick: NonNegInt
    access_count: NonNegInt = 0
    derived_from: list[MemoryId] = Field(default_factory=list)
    archived: bool = False

    @model_validator(mode="after")
    def _consistency(self) -> MemoryRecord:
        if self.last_accessed_tick < self.tick:
            raise ValueError("last_accessed_tick before creation tick")
        if self.type == "reflection" and not self.derived_from:
            raise ValueError("reflection memories must cite derived_from")
        return self


class AgentBundle(Contract):
    """Everything that travels with a migrating agent (README_STATE_SYNCHRONIZATION §5)."""

    simulation_id: SimulationId
    identity: AgentIdentity
    traits: Traits
    skills: dict[str, Unit] = Field(default_factory=dict)
    beliefs: list[BeliefUpdate] = Field(default_factory=list)
    goals: list[dict[str, Any]] = Field(default_factory=list)
    memories: list[MemoryRecord] = Field(default_factory=list)
    assessments: list[RelationshipAssessment] = Field(default_factory=list)
    carried_items: dict[str, NonNegInt] = Field(default_factory=dict)
    relationship_summary: list[str] = Field(default_factory=list)
    origin_town_id: TownId
    tx_id: UlidRef


# ---------------------------------------------------------------- what an agent knows
class PlaceView(Contract):
    location_id: LocationId
    kind: str
    routes: dict[LocationId, PosInt] = Field(default_factory=dict)  # neighbour -> travel ticks


class NodeKnowledge(Contract):
    node_id: NodeId
    location: LocationId
    resource: str


class RecipeKnowledge(Contract):
    recipe_id: str
    inputs: dict[str, PosInt] = Field(default_factory=dict)
    outputs: dict[str, PosInt]
    ticks: PosInt
    needs_structure: str | None = None


class StructureKnowledge(Contract):
    structure_type: str
    cost: dict[str, PosInt]
    ticks: PosInt
    needs_tools: bool


class KnowledgeView(Contract):
    """Stable facts the agent knows, passed with each observation.

    The public map, the agent's own starting knowledge and what it has since learned through
    ``explore``/``research``. Built by the town runtime from the world state; the agent never
    reads the world state itself (README_ARCHITECTURE: agents talk to the world only through
    observations, proposals and outcomes).
    """

    display_name: str
    town_name: str
    role: str
    home: LocationId | None = None
    places: list[PlaceView] = Field(default_factory=list)
    known_nodes: list[NodeKnowledge] = Field(default_factory=list)
    known_recipes: list[RecipeKnowledge] = Field(default_factory=list)
    structures: list[StructureKnowledge] = Field(default_factory=list)
    edible: list[str] = Field(default_factory=list)
    ticks_per_day: PosInt = 24


# ---------------------------------------------------------------- subjective state (mas.agents only)
class Belief(Contract):
    belief_id: BeliefId
    proposition: str = Field(min_length=1, max_length=200)
    confidence: Unit
    evidence_refs: list[str] = Field(default_factory=list)
    updated_tick: NonNegInt


class Goal(Contract):
    goal_id: GoalId
    description: str = Field(min_length=1, max_length=200)
    priority: Unit
    created_tick: NonNegInt


class Persona(Contract):
    """Sampled once at spawn from neutral pools (README_AGENT_PERSONALITY §4)."""

    values: list[str] = Field(default_factory=list)
    ambition: str | None = None


class MindState(Contract):
    """An agent's subjective state between decision cycles.

    Part of the town snapshot. Memories live in their own table (README_AGENT_MEMORY §2).
    """

    agent_id: AgentId
    persona: Persona = Field(default_factory=Persona)
    beliefs: list[Belief] = Field(default_factory=list)
    goals: list[Goal] = Field(default_factory=list)
    plan: Plan | None = None
    assessments: dict[str, RelationshipAssessment] = Field(default_factory=dict)
    known_agents: dict[str, str] = Field(default_factory=dict)  # agent_id -> name, as seen
    recent: list[str] = Field(default_factory=list)  # working memory: last intents and outcomes
    intents: dict[str, str] = Field(default_factory=dict)  # own proposal_id -> intent, for outcome memories
    cycles: NonNegInt = 0
    last_reflection_cycle: NonNegInt = 0
    importance_since_reflection: float = Field(default=0.0, ge=0)
    id_counter: NonNegInt = 0  # makes runtime-assigned IDs unique per agent
