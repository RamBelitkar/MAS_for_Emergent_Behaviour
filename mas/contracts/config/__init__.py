"""Configuration models.

``TownConfig`` is the fully resolved configuration of one town in one run: every layer
merged (README_CONFIGURATION §3), every referenced file included, model profiles attached.
Every config file is a *partial* ``TownConfig`` (same top-level section names), except
model profile files (``model_profile:``), experiment files (``experiment:``) and observer
files (``observer:``).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from mas.contracts.base import Contract, NonNegInt, PosInt
from mas.contracts.config.sections import (
    AgentRuntimeSection,
    BackupSection,
    ClockSection,
    CommunicationSection,
    DistributedSection,
    EconomySection,
    Endpoint,
    EventsSection,
    FaultToleranceSection,
    GovernanceSection,
    InstitutionsSection,
    LifecycleSection,
    MemorySection,
    ModelProfile,
    NeedsSection,
    NetworkSection,
    PopulationSection,
    RecipeDef,
    RelationshipsSection,
    ResourceDef,
    RuntimeSection,
    SchedulerSection,
    SecuritySection,
    SimulationSection,
    SubagentsSection,
    SyncSection,
    TownMitigationSection,
    TownSection,
    WorldEngineSection,
    WorldSection,
    WorldTemplateSection,
)

__all__ = [
    "ExperimentConfig",
    "ModelProfile",
    "ObserverConfig",
    "TownConfig",
]


class TownConfig(Contract):
    simulation: SimulationSection = Field(default_factory=SimulationSection)
    events: EventsSection = Field(default_factory=EventsSection)
    scheduler: SchedulerSection = Field(default_factory=SchedulerSection)
    clock: ClockSection = Field(default_factory=ClockSection)
    runtime: RuntimeSection = Field(default_factory=RuntimeSection)
    town: TownSection
    world_template: WorldTemplateSection
    world: WorldSection = Field(default_factory=WorldSection)
    needs: NeedsSection = Field(default_factory=NeedsSection)
    world_engine: WorldEngineSection = Field(default_factory=WorldEngineSection)
    resources: list[ResourceDef] = Field(min_length=1)
    recipes: list[RecipeDef] = Field(default_factory=list)
    economy: EconomySection = Field(default_factory=EconomySection)
    institutions: InstitutionsSection = Field(default_factory=InstitutionsSection)
    governance: GovernanceSection = Field(default_factory=GovernanceSection)
    population: PopulationSection
    agent_runtime: AgentRuntimeSection = Field(default_factory=AgentRuntimeSection)
    lifecycle: LifecycleSection = Field(default_factory=LifecycleSection)
    subagents: SubagentsSection = Field(default_factory=SubagentsSection)
    memory: MemorySection = Field(default_factory=MemorySection)
    communication: CommunicationSection = Field(default_factory=CommunicationSection)
    relationships: RelationshipsSection = Field(default_factory=RelationshipsSection)
    network: NetworkSection | None = None
    security: SecuritySection = Field(default_factory=SecuritySection)
    sync: SyncSection = Field(default_factory=SyncSection)
    distributed: DistributedSection = Field(default_factory=DistributedSection)
    fault_tolerance: FaultToleranceSection = Field(default_factory=FaultToleranceSection)
    backup: BackupSection = Field(default_factory=BackupSection)
    mitigation: TownMitigationSection = Field(default_factory=TownMitigationSection)
    model_profiles: dict[str, ModelProfile] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _cross_section_checks(self) -> TownConfig:
        resource_ids = {r.id for r in self.resources}
        if len(resource_ids) != len(self.resources):
            raise ValueError("duplicate resource ids")
        for node in self.world_template.nodes:
            if node.resource not in resource_ids:
                raise ValueError(f"node {node.id} produces unknown resource {node.resource!r}")
        for recipe in self.recipes:
            for res in (*recipe.inputs, *recipe.outputs):
                if res not in resource_ids:
                    raise ValueError(f"recipe {recipe.id} uses unknown resource {res!r}")
        for res in self.economy.starting_endowment:
            if res not in resource_ids:
                raise ValueError(f"starting_endowment uses unknown resource {res!r}")
        if (
            self.network
            and self.network.listen.port == self.town.api.port
            and self.network.listen.host
            in (
                self.town.api.host,
                "0.0.0.0",
            )
        ):
            raise ValueError("network.listen.port clashes with town.api.port")
        for pid, profile in self.model_profiles.items():
            if pid != profile.id:
                raise ValueError(f"model profile key {pid!r} != profile id {profile.id!r}")
        return self


# ---------------------------------------------------------------- experiments
class ExperimentBase(Contract):
    simulation: str = "simulation/default.yaml"
    towns: list[str] = Field(min_length=1)
    population_file: str | None = None


class Condition(Contract):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")
    overrides: dict[str, Any] = Field(default_factory=dict)
    # observer config for this condition (repository-relative); only a mitigation condition needs one
    observer_config: str | None = None


class SeedPolicy(Contract):
    strategy: Literal["sequential", "explicit"] = "sequential"
    start: int = 1000
    explicit: list[int] = Field(default_factory=list)


class Exclusion(Contract):
    degraded: bool = True
    invalid_output_rate_over: float = Field(default=0.1, ge=0, le=1)


class ExperimentSection(Contract):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")
    title: str
    hypotheses: list[str] = Field(default_factory=list)
    base: ExperimentBase
    conditions: list[Condition] = Field(min_length=1)
    repeats: PosInt = 1
    seeds: SeedPolicy = Field(default_factory=SeedPolicy)
    max_ticks: PosInt | None = None
    primary_metrics: list[str] = Field(default_factory=list)
    secondary_metrics: list[str] = Field(default_factory=list)
    analysis: str | None = None
    exclusion: Exclusion = Field(default_factory=Exclusion)

    @model_validator(mode="after")
    def _checks(self) -> ExperimentSection:
        ids = [c.id for c in self.conditions]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate condition ids")
        if self.seeds.strategy == "explicit" and len(self.seeds.explicit) < self.repeats:
            raise ValueError("explicit seeds: fewer seeds than repeats")
        return self

    def seed_for(self, repeat: int) -> int:
        if not 0 <= repeat < self.repeats:
            raise ValueError(f"repeat {repeat} out of range 0..{self.repeats - 1}")
        if self.seeds.strategy == "explicit":
            return self.seeds.explicit[repeat]
        return self.seeds.start + repeat


class ExperimentConfig(Contract):
    experiment: ExperimentSection


# ---------------------------------------------------------------- observer
class ObserverStorage(Contract):
    path: str = "data/observer.sqlite"
    export_dir: str = "datasets/"


class MitigationTrigger(Contract):
    kind: Literal["prediction", "detector", "schedule"]
    target: str | None = None
    detector: str | None = None
    probability: float | None = Field(default=None, ge=0, le=1)
    min_confidence: float | None = Field(default=None, ge=0, le=1)
    sustained_steps: PosInt = 1
    tick: NonNegInt | None = None


class MitigationAction(Contract):
    type: Literal[
        "information_injection",
        "diversity_exposure",
        "resource_relief",
        "rule_change",
        "transparency",
        "connectivity_change",
    ]
    scope: str | None = None
    rule: str | None = None
    duration_ticks: PosInt | None = None
    # selects facts, amounts and limits (e.g. {resource: food, qty: 2}); never text for agents
    parameters: dict[str, Any] = Field(default_factory=dict)


class MitigationPolicyRule(Contract):
    id: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    trigger: MitigationTrigger
    action: MitigationAction
    cooldown_ticks: NonNegInt = 100
    max_per_run: PosInt = 3


class ObserverMitigation(Contract):
    enabled: bool = False
    policy: list[MitigationPolicyRule] = Field(default_factory=list)

    @model_validator(mode="after")
    def _policy_needs_enabled(self) -> ObserverMitigation:
        if self.policy and not self.enabled:
            raise ValueError("mitigation policy given but mitigation.enabled is false")
        return self


class ObserverSection(Contract):
    listen: Endpoint = Field(default_factory=lambda: Endpoint(host="0.0.0.0", port=8301))
    api: Endpoint = Field(default_factory=lambda: Endpoint(port=8302))
    storage: ObserverStorage = Field(default_factory=ObserverStorage)
    metrics_window_ticks: PosInt = 50
    metrics_step_ticks: PosInt = 10
    verify_state_hashes: bool = True
    analysis_version: PosInt = 1
    detectors: list[str] = Field(
        default_factory=lambda: [
            "cooperation",
            "conformity",
            "power_concentration",
            "collusion",
            "diversity_loss",
            "convention",
        ]
    )
    mitigation: ObserverMitigation = Field(default_factory=ObserverMitigation)


class DetectorSettings(Contract):
    """Detector thresholds are defined per detector in M7; until then they are free-form numbers."""

    model_config = {"extra": "allow"}
    enabled: bool = True


class ChangeDetection(Contract):
    method: Literal["bocpd", "cusum"] = "bocpd"
    hazard: float = Field(default=0.01, gt=0, lt=1)


class NullModels(Contract):
    random_runs: PosInt = 20
    shuffles: PosInt = 100


class EmergenceSection(Contract):
    change_detection: ChangeDetection = Field(default_factory=ChangeDetection)
    detectors: dict[str, DetectorSettings] = Field(default_factory=dict)
    null_models: NullModels = Field(default_factory=NullModels)


class ObserverConfig(Contract):
    observer: ObserverSection = Field(default_factory=ObserverSection)
    emergence: EmergenceSection = Field(default_factory=EmergenceSection)
