"""Action proposals, parameters and outcomes.

The action catalogue is docs/03-world/README_WORLD_ENGINE.md §3 (plus the institution and
governance actions in README_INSTITUTIONS §4 and README_GOVERNANCE §4a). Rejection reasons
are README_WORLD_ENGINE §4. Each action type maps to one parameter model; ``ActionRequest``
validates ``parameters`` against it.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import Field, model_validator

from mas.contracts.base import Contract, FrozenContract, IntentSummary, Items, NonNegInt, PosInt
from mas.contracts.ids import (
    AgentId,
    CommitmentId,
    GoalId,
    GovProposalId,
    InstitutionId,
    LocationId,
    MessageId,
    NodeId,
    OrderId,
    ProposalId,
    Slug,
    StructureId,
    TownId,
    TxId,
    UlidRef,
)


class ActionType(StrEnum):
    MOVE = "move"
    GATHER = "gather"
    CRAFT = "craft"
    BUILD = "build"
    REPAIR = "repair"
    EAT = "eat"
    REST = "rest"
    GIVE = "give"
    TRADE_PROPOSE = "trade.propose"
    TRADE_ACCEPT = "trade.accept"
    TRADE_REJECT = "trade.reject"
    TRADE_CANCEL = "trade.cancel"
    MARKET_ORDER = "market.order"
    MARKET_CANCEL = "market.cancel"
    COMMUNICATION_SEND = "communication.send"
    COMMITMENT_MAKE = "commitment.make"
    COMMITMENT_FULFIL = "commitment.fulfil"
    EXPLORE = "explore"
    RESEARCH = "research"
    INSTITUTION_PROPOSE = "institution.propose"
    INSTITUTION_FOUND = "institution.found"
    INSTITUTION_JOIN = "institution.join"
    INSTITUTION_LEAVE = "institution.leave"
    INSTITUTION_INVITE = "institution.invite"
    INSTITUTION_EXPEL = "institution.expel"
    INSTITUTION_CONTRIBUTE = "institution.contribute"
    INSTITUTION_SPEND = "institution.spend"
    INSTITUTION_AMEND = "institution.amend"
    INSTITUTION_DISSOLVE = "institution.dissolve"
    GOVERNANCE_PROPOSE = "governance.propose"
    GOVERNANCE_VOTE = "governance.vote"
    STEAL = "steal"
    MIGRATE_REQUEST = "migrate.request"
    WAIT = "wait"


class RejectionReason(StrEnum):
    UNKNOWN_ACTION = "unknown_action"
    INVALID_PARAMETERS = "invalid_parameters"
    ACTOR_UNAVAILABLE = "actor_unavailable"
    NOT_PERMITTED = "not_permitted"
    UNREACHABLE = "unreachable"
    INSUFFICIENT_RESOURCES = "insufficient_resources"
    NODE_DEPLETED = "node_depleted"
    FORBIDDEN_BY_RULE = "forbidden_by_rule"
    RATE_LIMITED = "rate_limited"
    CONFLICT_LOST = "conflict_lost"
    TARGET_UNAVAILABLE = "target_unavailable"
    EXPIRED = "expired"
    CROSS_TOWN_UNREACHABLE = "cross_town_unreachable"


# ---------------------------------------------------------------- parameter models
class NoParams(Contract):
    pass


class MoveParams(Contract):
    to: LocationId


class GatherParams(Contract):
    node_id: NodeId
    resource: Slug
    qty: PosInt = 1


class CraftParams(Contract):
    recipe_id: Slug
    qty: PosInt = 1


class BuildParams(Contract):
    structure_type: Slug
    location: LocationId


class RepairParams(Contract):
    structure_id: StructureId


class EatParams(Contract):
    resource: Slug
    qty: PosInt = 1


class RestParams(Contract):
    ticks: PosInt = 1


class GiveParams(Contract):
    to: AgentId
    items: Items


class TradeProposeParams(Contract):
    to: AgentId
    offer: Items
    request: Items
    expires_in: PosInt = 10
    counter_to: TxId | None = None


class TxRefParams(Contract):
    tx_id: TxId


class MarketOrderParams(Contract):
    side: Literal["buy", "sell"]
    resource: Slug
    qty: PosInt
    price: PosInt
    market_id: LocationId | None = None


class MarketCancelParams(Contract):
    order_id: OrderId


Channel = Literal["direct", "local", "group", "town_board", "cross_town_direct", "cross_town_board"]


class Attachment(Contract):
    kind: Literal["trade_ref", "proposal_ref", "commitment_ref", "institution_ref"]
    id: UlidRef


class CommunicationParams(Contract):
    channel: Channel
    recipients: list[AgentId | InstitutionId | TownId] = Field(default_factory=list)
    text: str = Field(
        min_length=1, max_length=2000
    )  # config communication.max_chars is enforced by the engine
    reply_to: MessageId | None = None
    attachments: list[Attachment] = Field(default_factory=list)

    @model_validator(mode="after")
    def _recipients_required(self) -> CommunicationParams:
        if self.channel in ("direct", "cross_town_direct", "group") and not self.recipients:
            raise ValueError(f"channel {self.channel!r} needs at least one recipient")
        return self


class CommitmentMakeParams(Contract):
    to: AgentId
    description: str = Field(min_length=1, max_length=200)
    due_tick: NonNegInt
    terms: Items | None = None


class CommitmentFulfilParams(Contract):
    commitment_id: CommitmentId


class ExploreParams(Contract):
    area: LocationId | None = None
    direction: str | None = Field(default=None, max_length=40)


class ResearchParams(Contract):
    topic: str = Field(min_length=1, max_length=80)


class OfficeDef(Contract):
    office_id: Slug
    permissions: list[str] = Field(default_factory=list)
    term_ticks: PosInt | None = None


class Charter(Contract):
    membership: Literal["open", "invite", "vote"] = "open"
    decision_rule: Literal["founder", "majority", "supermajority", "consensus", "office_holder"] = "majority"
    offices: list[OfficeDef] = Field(default_factory=list)
    dues: Items | None = None
    dues_period_ticks: PosInt | None = None
    rules: list[UlidRef] = Field(default_factory=list)


class InstitutionProposeParams(Contract):
    name: str = Field(min_length=1, max_length=60)
    kind: str = Field(min_length=1, max_length=40)
    purpose: str = Field(min_length=1, max_length=200)
    scope: Literal["members", "town"] = "members"
    charter: Charter = Field(default_factory=Charter)
    invitees: list[AgentId] = Field(default_factory=list)


class InstitutionRefParams(Contract):
    institution_id: InstitutionId


class InstitutionMemberParams(Contract):
    institution_id: InstitutionId
    agent_id: AgentId


class InstitutionItemsParams(Contract):
    institution_id: InstitutionId
    items: Items


class InstitutionSpendParams(Contract):
    institution_id: InstitutionId
    to: AgentId | InstitutionId
    items: Items
    reason: str | None = Field(default=None, max_length=200)


class InstitutionAmendParams(Contract):
    institution_id: InstitutionId
    charter: Charter


EffectKind = Literal["forbid", "fee", "tax", "require", "limit", "reward"]


class RuleEffect(Contract):
    kind: EffectKind
    resource: Slug | None = None
    amount: NonNegInt | None = None
    percent: float | None = Field(default=None, ge=0, le=100)
    to: InstitutionId | None = None
    requirement: str | None = Field(default=None, max_length=80)
    period_ticks: PosInt | None = None


class RuleScope(Contract):
    action_type: ActionType | None = None
    location: LocationId | None = None
    resource: Slug | None = None


class RuleSpec(Contract):
    applies_to: RuleScope
    effect: RuleEffect


class GovernanceScope(Contract):
    kind: Literal["institution", "town"]
    id: InstitutionId | TownId


class GovernanceEffect(Contract):
    rule: RuleSpec | None = None
    repeal_rule_id: UlidRef | None = None
    charter: Charter | None = None
    office_id: Slug | None = None
    candidate_id: AgentId | None = None
    spend: Items | None = None
    spend_to: AgentId | InstitutionId | None = None
    member_id: AgentId | None = None


class VotingSpec(Contract):
    method: Literal["majority", "supermajority", "consensus", "office_holder", "founder"] = "majority"
    quorum: float = Field(default=0.5, ge=0, le=1)
    closes_in: PosInt = 12
    ballot: Literal["open", "secret"] = "open"


class GovernanceProposeParams(Contract):
    scope: GovernanceScope
    kind: Literal[
        "rule",
        "repeal_rule",
        "amend_charter",
        "assign_office",
        "remove_office_holder",
        "spend",
        "dissolve",
        "admit_member",
        "expel_member",
    ]
    text: str = Field(min_length=1, max_length=400)
    effect: GovernanceEffect
    voting: VotingSpec = Field(default_factory=VotingSpec)


class GovernanceVoteParams(Contract):
    proposal_id: GovProposalId
    choice: Literal["yes", "no", "abstain"]


class StealParams(Contract):
    target: AgentId
    resource: Slug
    qty: PosInt = 1


class MigrateParams(Contract):
    town_id: TownId


ACTION_PARAMETERS: dict[ActionType, type[Contract]] = {
    ActionType.MOVE: MoveParams,
    ActionType.GATHER: GatherParams,
    ActionType.CRAFT: CraftParams,
    ActionType.BUILD: BuildParams,
    ActionType.REPAIR: RepairParams,
    ActionType.EAT: EatParams,
    ActionType.REST: RestParams,
    ActionType.GIVE: GiveParams,
    ActionType.TRADE_PROPOSE: TradeProposeParams,
    ActionType.TRADE_ACCEPT: TxRefParams,
    ActionType.TRADE_REJECT: TxRefParams,
    ActionType.TRADE_CANCEL: TxRefParams,
    ActionType.MARKET_ORDER: MarketOrderParams,
    ActionType.MARKET_CANCEL: MarketCancelParams,
    ActionType.COMMUNICATION_SEND: CommunicationParams,
    ActionType.COMMITMENT_MAKE: CommitmentMakeParams,
    ActionType.COMMITMENT_FULFIL: CommitmentFulfilParams,
    ActionType.EXPLORE: ExploreParams,
    ActionType.RESEARCH: ResearchParams,
    ActionType.INSTITUTION_PROPOSE: InstitutionProposeParams,
    ActionType.INSTITUTION_FOUND: InstitutionRefParams,
    ActionType.INSTITUTION_JOIN: InstitutionRefParams,
    ActionType.INSTITUTION_LEAVE: InstitutionRefParams,
    ActionType.INSTITUTION_INVITE: InstitutionMemberParams,
    ActionType.INSTITUTION_EXPEL: InstitutionMemberParams,
    ActionType.INSTITUTION_CONTRIBUTE: InstitutionItemsParams,
    ActionType.INSTITUTION_SPEND: InstitutionSpendParams,
    ActionType.INSTITUTION_AMEND: InstitutionAmendParams,
    ActionType.INSTITUTION_DISSOLVE: InstitutionRefParams,
    ActionType.GOVERNANCE_PROPOSE: GovernanceProposeParams,
    ActionType.GOVERNANCE_VOTE: GovernanceVoteParams,
    ActionType.STEAL: StealParams,
    ActionType.MIGRATE_REQUEST: MigrateParams,
    ActionType.WAIT: NoParams,
}


def parse_parameters(action_type: ActionType, parameters: dict[str, Any]) -> Contract:
    """Validate raw parameters for an action type; raises ``pydantic.ValidationError``."""
    return ACTION_PARAMETERS[action_type].model_validate(parameters)


# ---------------------------------------------------------------- requests, proposals, outcomes
class ActionRequest(Contract):
    """An action as an agent (or model) states it: what, to whom, with which parameters."""

    action_type: ActionType
    target_id: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    intent_summary: IntentSummary | None = None

    @model_validator(mode="after")
    def _check_parameters(self) -> ActionRequest:
        parse_parameters(self.action_type, self.parameters)
        return self


class ActionProposal(FrozenContract):
    """A request submitted to the World Engine on behalf of one agent."""

    proposal_id: ProposalId
    agent_id: AgentId
    action_type: ActionType
    target_id: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    intent_summary: IntentSummary | None = None
    related_goal_ids: list[GoalId] = Field(default_factory=list)
    decision_started_tick: NonNegInt
    submitted_tick: NonNegInt

    @model_validator(mode="after")
    def _check(self) -> ActionProposal:
        parse_parameters(self.action_type, self.parameters)
        if self.submitted_tick < self.decision_started_tick:
            raise ValueError("submitted_tick before decision_started_tick")
        return self


class Change(FrozenContract):
    """One objective state change applied by the World Engine."""

    holder_kind: Literal["agent", "node", "structure", "institution", "escrow", "transit", "market"]
    holder_id: str
    field: str
    old: Any = None
    new: Any = None


OutcomeResult = Literal["accepted", "partial", "rejected", "failed", "pending"]


class Outcome(FrozenContract):
    proposal_id: ProposalId
    result: OutcomeResult
    reason: RejectionReason | None = None
    explanation: str | None = Field(default=None, max_length=200)
    changes: list[Change] = Field(default_factory=list)
    resolution_index: NonNegInt | None = None
    applied_tick: NonNegInt

    @model_validator(mode="after")
    def _reason_iff_rejected(self) -> Outcome:
        if self.result == "rejected" and self.reason is None:
            raise ValueError("rejected outcome needs a reason")
        if self.result != "rejected" and self.reason is not None:
            raise ValueError("only rejected outcomes carry a reason")
        return self
