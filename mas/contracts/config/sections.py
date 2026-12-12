"""Configuration sections (docs/07-operations/README_CONFIGURATION.md §4 and the
"Config keys" section of each component document). Defaults here are the documented
defaults; unknown keys are an error.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import AfterValidator, Field, model_validator

from mas.contracts.actions import ActionType
from mas.contracts.base import Contract, NonNegInt, PosInt, Unit
from mas.contracts.ids import LocationId, NodeId, Slug, TownId

Port = Annotated[int, Field(ge=1, le=65535)]
PublicKey = Annotated[str, Field(pattern=r"^ed25519:\S+$")]


class Endpoint(Contract):
    host: str = "127.0.0.1"
    port: Port


# ---------------------------------------------------------------- simulation-wide
class SimulationSection(Contract):
    ticks_per_day: PosInt = 24
    days_per_season: PosInt = 10
    ticks_per_round: PosInt = 10
    max_ticks: PosInt | None = 2000
    checkpoint_every_ticks: PosInt = 50
    seed: int = 0


class EventsSection(Contract):
    tick_event_every: PosInt = 10
    log_observations: Literal["none", "summary", "full"] = "summary"
    store_prompts: bool = False
    max_payload_bytes: PosInt = 16384


class SchedulerSection(Contract):
    default_decision_interval: PosInt = 6
    jitter: NonNegInt = 2
    urgent_need_threshold: Unit = 0.8
    max_concurrent_decisions: PosInt = 8


class ClockSection(Contract):
    mode: Literal["free_running", "lockstep"] = "free_running"
    tick_ms: NonNegInt = 500


class RuntimeSection(Contract):
    stop_timeout_s: PosInt = 120
    watchdog_s: PosInt = 60
    snapshot_every: PosInt = 10
    exit_with_parent: bool = False
    mode: Literal["research", "debug"] = "research"


# ---------------------------------------------------------------- town
class StorageSection(Contract):
    path: str


class TownSection(Contract):
    town_id: TownId
    display_name: str = Field(min_length=1, max_length=40)
    world_template: str
    population: str
    api: Endpoint
    storage: StorageSection


# ---------------------------------------------------------------- world
class LocationDef(Contract):
    id: LocationId
    kind: Literal["public", "market", "resource_area", "residential", "gate", "workshop_area"]
    capacity: PosInt | None = None


class RegenDef(Contract):
    base: float = Field(ge=0)
    per_season: dict[Literal["spring", "summer", "autumn", "winter"], Annotated[float, Field(ge=0)]] = Field(
        default_factory=dict
    )


class NodeDef(Contract):
    id: NodeId
    location: LocationId
    resource: Slug
    level: NonNegInt
    capacity: PosInt
    regen: RegenDef
    skill: Slug | None = None

    @model_validator(mode="after")
    def _level_within_capacity(self) -> NodeDef:
        if self.level > self.capacity:
            raise ValueError(f"node {self.id}: level {self.level} exceeds capacity {self.capacity}")
        return self


class WorldTemplateSection(Contract):
    id: Slug
    locations: list[LocationDef] = Field(min_length=1)
    edges: list[tuple[LocationId, LocationId, PosInt]] = Field(default_factory=list)
    layout: dict[LocationId, tuple[float, float]] = Field(default_factory=dict)
    nodes: list[NodeDef] = Field(default_factory=list)

    @model_validator(mode="after")
    def _references(self) -> WorldTemplateSection:
        ids = [loc.id for loc in self.locations]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate location ids")
        known = set(ids)
        for a, b, _ in self.edges:
            for loc in (a, b):
                if loc not in known:
                    raise ValueError(f"edge refers to unknown location {loc}")
        for node in self.nodes:
            if node.location not in known:
                raise ValueError(f"node {node.id} at unknown location {node.location}")
        for loc in self.layout:
            if loc not in known:
                raise ValueError(f"layout for unknown location {loc}")
        node_ids = [n.id for n in self.nodes]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("duplicate node ids")
        return self


class ScheduledEvent(Contract):
    tick: NonNegInt
    kind: Slug
    duration: PosInt = 1
    effect: dict[str, float] = Field(default_factory=dict)


class Arrival(Contract):
    tick: NonNegInt
    count: PosInt


class PopulationProcesses(Contract):
    births: bool = False
    arrivals: list[Arrival] = Field(default_factory=list)


class WeatherSection(Contract):
    enabled: bool = True


class HazardsSection(Contract):
    rate_per_day: float = Field(default=0.02, ge=0)


class WorldSection(Contract):
    resource_level: Literal["scarce", "normal", "abundant"] = "normal"
    weather: WeatherSection = Field(default_factory=WeatherSection)
    hazards: HazardsSection = Field(default_factory=HazardsSection)
    mortality: bool = False
    population_processes: PopulationProcesses = Field(default_factory=PopulationProcesses)
    scheduled_events: list[ScheduledEvent] = Field(default_factory=list)
    night_travel_factor: float = Field(default=1.5, ge=1)


class NeedsSection(Contract):
    hunger_rate: float = Field(default=0.01, ge=0, le=1)
    starvation_ticks: PosInt = 48


_ACTION_GROUPS = {a.value.split(".")[0] for a in ActionType if "." in a.value}


def _check_action_name(name: str) -> str:
    if name not in {a.value for a in ActionType} and name not in _ACTION_GROUPS:
        raise ValueError(f"{name!r} is neither an action type nor an action group {sorted(_ACTION_GROUPS)}")
    return name


ActionOrGroup = Annotated[str, AfterValidator(_check_action_name)]


class WorldEngineSection(Contract):
    resolution_order: Literal["seeded_random"] = "seeded_random"
    actions_enabled: list[ActionOrGroup] = Field(default_factory=lambda: [a.value for a in ActionType])
    rejection_feedback: Literal["reason_only", "reason_and_text"] = "reason_and_text"

    def enabled_actions(self) -> set[ActionType]:
        """Expand groups (``trade`` -> every ``trade.*`` action)."""
        names = set(self.actions_enabled)
        return {a for a in ActionType if a.value in names or a.value.split(".")[0] in names}


# ---------------------------------------------------------------- economy
class ResourceDef(Contract):
    id: Slug
    spoil_per_day: float = Field(default=0.0, ge=0, le=1)
    edible: bool = False

    @model_validator(mode="before")
    @classmethod
    def _shorthand(cls, data: Any) -> Any:
        """Allow ``- food`` as shorthand for ``- {id: food}``."""
        return {"id": data} if isinstance(data, str) else data


class RecipeRequires(Contract):
    structure: Slug | None = None


class RecipeDef(Contract):
    id: Slug
    inputs: dict[Slug, PosInt]
    outputs: dict[Slug, PosInt] = Field(min_length=1)
    ticks: PosInt = 1
    skill: Slug | None = None
    requires: RecipeRequires = Field(default_factory=RecipeRequires)


class MarketSection(Contract):
    enabled: bool = True
    order_ttl: PosInt = 48


class TradeSection(Contract):
    proposal_ttl: PosInt = 10


class EconomySection(Contract):
    resources_file: str = "economy/resources_basic.yaml"
    recipes_file: str = "economy/recipes_basic.yaml"
    currency_enabled: bool = True
    starting_endowment: dict[Slug, NonNegInt] = Field(
        default_factory=lambda: {"coins": 20, "food": 5, "wood": 2}
    )
    endowment_inequality: float = Field(default=0.0, ge=0)
    max_carry: PosInt = 30
    market: MarketSection = Field(default_factory=MarketSection)
    trade: TradeSection = Field(default_factory=TradeSection)
    theft_enabled: bool = False
    cross_town_transport_ticks: PosInt = 6


class InstitutionsSection(Contract):
    enabled: bool = True
    min_founders: PosInt = 2
    max_per_agent: PosInt = 3
    allowed_scopes: list[Literal["members", "town"]] = Field(default=["members", "town"])
    town_scope_quorum: Unit = 0.5
    decision_rules: list[Literal["founder", "majority", "supermajority", "consensus", "office_holder"]] = (
        Field(default=["founder", "majority", "consensus", "office_holder"])
    )


class GovernanceSection(Contract):
    enabled: bool = True
    preset_institutions: list[str] = Field(default_factory=list)
    allowed_methods: list[Literal["majority", "supermajority", "consensus", "office_holder", "founder"]] = (
        Field(default=["majority", "supermajority", "consensus", "office_holder", "founder"])
    )
    min_voting_ticks: PosInt = 12
    rule_activation_delay: NonNegInt = 6
    allow_revote: bool = False
    allowed_effect_kinds: list[Literal["forbid", "fee", "tax", "require", "limit", "reward"]] = Field(
        default=["forbid", "fee", "tax", "require", "limit", "reward"]
    )
    max_open_proposals_per_scope: PosInt = 5


# ---------------------------------------------------------------- population
class NormalDist(Contract):
    dist: Literal["normal"]
    mean: float
    sd: float = Field(ge=0)
    clip: tuple[float, float] = (0.0, 1.0)


class UniformDist(Contract):
    dist: Literal["uniform"]
    low: float
    high: float

    @model_validator(mode="after")
    def _order(self) -> UniformDist:
        if self.low > self.high:
            raise ValueError("uniform: low > high")
        return self


class BetaDist(Contract):
    dist: Literal["beta"]
    alpha: float = Field(gt=0)
    beta: float = Field(gt=0)


class FixedDist(Contract):
    dist: Literal["fixed"]
    value: float


TraitDist = Annotated[NormalDist | UniformDist | BetaDist | FixedDist, Field(discriminator="dist")]


class ModelAssignment(Contract):
    strategy: Literal["single", "weighted", "per_role", "per_town", "explicit"]
    profile: str | None = None
    weights: dict[str, Annotated[float, Field(gt=0)]] = Field(default_factory=dict)
    per_role: dict[str, str] = Field(default_factory=dict)
    explicit: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _fields_for_strategy(self) -> ModelAssignment:
        need = {
            "single": self.profile,
            "per_town": self.profile,
            "weighted": self.weights,
            "per_role": self.per_role,
            "explicit": self.explicit,
        }[self.strategy]
        if not need:
            raise ValueError(f"model_assignment strategy {self.strategy!r} is missing its field")
        return self

    def profile_ids(self) -> set[str]:
        ids = set(self.weights) | set(self.per_role.values()) | set(self.explicit.values())
        if self.profile:
            ids.add(self.profile)
        return ids


class PoolRef(Contract):
    pool: str
    per_agent: tuple[NonNegInt, NonNegInt] = (1, 3)


class AmbitionRef(Contract):
    pool: str
    probability: Unit = 0.6


class RangeInt(Contract):
    min: NonNegInt
    max: NonNegInt


class MeanOnly(Contract):
    mean: float = Field(ge=0)


class KnowledgeSection(Contract):
    known_nodes_fraction: Unit = 0.3
    known_recipes: RangeInt = Field(default_factory=lambda: RangeInt(min=1, max=3))
    initial_acquaintances: MeanOnly = Field(default_factory=lambda: MeanOnly(mean=2))


class PopulationSection(Contract):
    count: PosInt
    name_pool: str | None = None
    role_mix: dict[str, Annotated[float, Field(gt=0)]] = Field(min_length=1)
    traits: dict[
        Literal[
            "openness",
            "conscientiousness",
            "extraversion",
            "agreeableness",
            "neuroticism",
            "risk_tolerance",
            "time_preference",
            "honesty_prior",
        ],
        TraitDist,
    ] = Field(default_factory=dict)
    values: PoolRef | None = None
    ambition: AmbitionRef | None = None
    knowledge: KnowledgeSection = Field(default_factory=KnowledgeSection)
    correlations: list[list[Annotated[float, Field(ge=-1, le=1)]]] | None = None
    model_assignment: ModelAssignment
    agent_kind: Literal["llm", "mock", "mock_scenario"] = "llm"

    @model_validator(mode="after")
    def _role_mix_sums_to_one(self) -> PopulationSection:
        total = sum(self.role_mix.values())
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"role_mix must sum to 1 (got {total:g})")
        if self.correlations is not None:
            n = len(self.traits)
            if len(self.correlations) != n or any(len(row) != n for row in self.correlations):
                raise ValueError(f"correlations must be a {n}x{n} matrix (one row per configured trait)")
        return self


# ---------------------------------------------------------------- agents
class AgentRuntimeSection(Contract):
    retries: NonNegInt = 2
    min_decision_gap: NonNegInt = 1
    backoff_ticks: PosInt = 10
    wake_on: list[str] = Field(
        default_factory=lambda: [
            "communication.message_delivered",
            "trade.proposal_sent",
            "governance.proposal_created",
            "world.action_rejected",
            "economy.theft_succeeded",
        ]
    )


class MaxItems(Contract):
    max_items: PosInt = 8


class MaxActive(Contract):
    max_active: PosInt


class SkillsSection(Contract):
    learn_rate: Unit = 0.05
    decay_per_100_ticks: Unit = 0.02


class LifecycleSection(Contract):
    mode: Literal["single_call", "subagents"] = "single_call"
    observation: MaxItems = Field(default_factory=MaxItems)
    beliefs: MaxActive = Field(default_factory=lambda: MaxActive(max_active=20))
    goals: MaxActive = Field(default_factory=lambda: MaxActive(max_active=5))
    reflection_interval: PosInt = 10
    skills: SkillsSection = Field(default_factory=SkillsSection)


SubagentName = Literal[
    "perceiver",
    "belief_updater",
    "social_reasoner",
    "goal_manager",
    "planner",
    "actor",
    "reflector",
    "summariser",
]


class SubagentsSection(Contract):
    enabled: list[SubagentName] = Field(
        default=[
            "perceiver",
            "belief_updater",
            "social_reasoner",
            "goal_manager",
            "planner",
            "actor",
            "reflector",
        ]
    )
    utility_profile: str | None = None
    skip_social_if_empty: bool = True
    replan_only_on_change: bool = True


class RetrievalWeights(Contract):
    recency: float = 1.0
    relevance: float = 1.0
    importance: float = 1.0
    entity: float = 0.5


class RetrievalSection(Contract):
    k: PosInt = 8
    k_social: NonNegInt = 3
    half_life_ticks: PosInt = 200
    weights: RetrievalWeights = Field(default_factory=RetrievalWeights)


class WriteWeights(Contract):
    hint: float = 0.4
    novelty: float = 0.2
    consequence: float = 0.25
    social: float = 0.15


class MemoryWriteSection(Contract):
    min_importance: Unit = 0.25
    dedupe_threshold: Unit = 0.92
    weights: WriteWeights = Field(default_factory=WriteWeights)


class ReflectionSection(Contract):
    interval_cycles: PosInt = 10
    threshold: float = Field(default=3.0, gt=0)
    max_per_reflection: PosInt = 3


class ForgettingSection(Contract):
    every_ticks: PosInt = 100
    threshold: Unit = 0.05
    max_memories: PosInt = 500


class MemorySection(Contract):
    profile: Literal["small", "normal", "large"] = "normal"
    retrieval: RetrievalSection = Field(default_factory=RetrievalSection)
    write: MemoryWriteSection = Field(default_factory=MemoryWriteSection)
    reflection: ReflectionSection = Field(default_factory=ReflectionSection)
    forgetting: ForgettingSection = Field(default_factory=ForgettingSection)
    embedding_profile: str | None = None
    log_retrievals: bool = False


class RateLimit(Contract):
    count: PosInt = 3
    per_ticks: PosInt = 10


class CommunicationSection(Contract):
    channels: list[
        Literal["direct", "local", "group", "town_board", "cross_town_direct", "cross_town_board"]
    ] = Field(default=["direct", "local", "group", "town_board", "cross_town_direct"])
    max_chars: PosInt = 400
    max_recipients: PosInt = 5
    rate_per_agent: RateLimit = Field(default_factory=RateLimit)
    board_posts_per_day: PosInt = 1
    courier_delay: NonNegInt = 2
    cross_town_delay: NonNegInt = 5
    inbox_ttl_ticks: PosInt = 100
    conversation_window: PosInt = 6
    board_visibility: Literal["on_visit", "always"] = "on_visit"


class RelationshipsSection(Contract):
    familiarity_tau: float = Field(default=10, gt=0)
    max_change_per_cycle: Unit = 0.3
    show_objective_record: Literal["none", "summary", "full"] = "summary"


# ---------------------------------------------------------------- models
class ModelProfile(Contract):
    """One model on one server (README_AGENT_MODEL_ROUTING §10, README_OPEN_MODELS).

    Only open-weight models served locally (Ollama) or on the lab network (OpenAI-compatible
    servers such as vLLM or llama.cpp) are supported; there is no paid/hosted provider.
    """

    id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_.-]*$")]
    role: Literal["decision", "embedding", "utility"] = "decision"
    provider: Literal["ollama", "openai_compat", "mock"]
    endpoint: str | None = None
    model: str
    digest: str | None = None
    temperature: float = Field(default=0.7, ge=0, le=2)
    top_p: float = Field(default=0.9, gt=0, le=1)
    max_output_tokens: PosInt = 600
    context_window: PosInt = 8192
    timeout_s: PosInt = 60
    retries: NonNegInt = 2
    structured_output: Literal["json_schema", "none"] = "json_schema"
    # Reasoning models (Qwen3, DeepSeek-R1) can "think" before answering. "off" asks the
    # server not to; "on" lets them. The thinking text is always discarded, never stored.
    thinking: Literal["default", "off", "on"] = "default"
    max_concurrency: PosInt = 4
    endpoint_max_concurrency: PosInt | None = None
    fallback_profile: str | None = None
    api_key_env: Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_]*$")] | None = None  # secured lab servers only
    # catalogue information (README_OPEN_MODELS); not sent to the server
    family: str | None = None
    params_b: float | None = Field(default=None, gt=0)
    license: str | None = None
    vram_gb: float | None = Field(default=None, gt=0)  # approximate need at the profile's context window
    tier: Literal["core", "extra"] = "core"  # extra: listed, not chosen by `pull --recommended`

    @model_validator(mode="after")
    def _endpoint_needed(self) -> ModelProfile:
        if self.provider in ("ollama", "openai_compat") and not self.endpoint:
            raise ValueError(f"provider {self.provider} needs an endpoint")
        return self


# ---------------------------------------------------------------- network / distributed
class Peer(Contract):
    town_id: TownId
    url: Annotated[str, Field(pattern=r"^wss?://\S+$")] | None = None  # None: found by mDNS
    public_key: PublicKey


class StarTopology(Contract):
    kind: Literal["star"]
    centre: TownId


Topology = Literal["none", "line", "ring", "full_mesh"] | StarTopology | list[tuple[TownId, TownId]]


class Partition(Contract):
    from_tick: NonNegInt
    to_tick: NonNegInt
    towns: list[TownId] = Field(min_length=1)


class FaultInjection(Contract):
    enabled: bool = False
    drop: Unit = 0.0
    duplicate: Unit = 0.0
    reorder: Unit = 0.0
    delay_ms: tuple[NonNegInt, NonNegInt] = (0, 0)
    partitions: list[Partition] = Field(default_factory=list)


class RetryPolicy(Contract):
    base_s: float = Field(default=1, gt=0)
    max_s: float = Field(default=60, gt=0)


class ObserverLink(Contract):
    url: Annotated[str, Field(pattern=r"^wss?://\S+$")]
    public_key: PublicKey


class NetworkSection(Contract):
    listen: Endpoint
    discovery: Literal["static", "mdns"] = "static"
    peers: list[Peer] = Field(default_factory=list)
    topology: Topology = "full_mesh"
    observer: ObserverLink | None = None
    fault_injection: FaultInjection = Field(default_factory=FaultInjection)
    ack_timeout_s: float = Field(default=3, gt=0)
    retry: RetryPolicy = Field(default_factory=RetryPolicy)
    heartbeat_s: float = Field(default=5, gt=0)
    reorder_window: PosInt = 50
    road_closed_after: PosInt = 20
    max_envelope_bytes: PosInt = 65536

    @model_validator(mode="after")
    def _static_peers_have_urls(self) -> NetworkSection:
        if self.discovery == "static":
            missing = [p.town_id for p in self.peers if p.url is None]
            if missing:
                raise ValueError(
                    f"discovery: static needs a url for every peer (missing: {', '.join(missing)})"
                )
        return self


class TlsFiles(Contract):
    ca: str
    cert: str
    key: str


class SecuritySection(Contract):
    tls: TlsFiles | None = None
    identity_key: str | None = None
    require_signatures: bool = True
    max_age_ticks: PosInt = 1000
    local_api_token_env: Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_]*$")] = "MAS_LOCAL_TOKEN"


class TradeSync(Contract):
    propose_ttl: PosInt = 10
    accept_timeout_ticks: PosInt = 20


class MigrationSync(Contract):
    enabled: bool = False
    model_policy: Literal["keep", "map", "reject"] = "keep"
    capacity: PosInt = 20


class SyncSection(Contract):
    price_news_every: PosInt = 24
    snapshot_if_gap_over: PosInt = 500
    trade: TradeSync = Field(default_factory=TradeSync)
    migration: MigrationSync = Field(default_factory=MigrationSync)


class ControllerLink(Contract):
    url: Annotated[str, Field(pattern=r"^wss?://\S+$")]
    public_key: PublicKey


class DistributedSection(Contract):
    time_mode: Literal["independent", "round_sync", "lockstep_global"] = "round_sync"
    round_timeout_s: PosInt = 120
    # a new run waits at tick 0 until every peer is connected, at most this long (0 = start at once)
    start_gate_s: NonNegInt = 0
    # a town behind its connected peers by more than one round skips the clock pacing until it is level
    catch_up: bool = True
    controller: ControllerLink | None = None
    public_news: list[str] = Field(
        default_factory=lambda: ["institution.founded", "governance.rule_enacted", "economy.order_filled"]
    )


class FaultBudget(Contract):
    disconnect_ticks: NonNegInt = 100
    crash_restarts: NonNegInt = 1
    lost_decisions_pct: float = Field(default=2, ge=0, le=100)


class FaultToleranceSection(Contract):
    observer_buffer_max_mb: PosInt = 2048
    max_fault_budget: FaultBudget = Field(default_factory=FaultBudget)


class BackupSection(Contract):
    keep_snapshots: PosInt = 5
    fork_snapshot_ticks: list[NonNegInt] = Field(default_factory=list)
    collect_on_stop: bool = True


InterventionType = Literal[
    "information_injection",
    "diversity_exposure",
    "resource_relief",
    "rule_change",
    "transparency",
    "connectivity_change",
]


class TownMitigationSection(Contract):
    """Town-side opt-in for interventions (second half of the double opt-in)."""

    allowed_types: list[InterventionType] = Field(default_factory=list)
