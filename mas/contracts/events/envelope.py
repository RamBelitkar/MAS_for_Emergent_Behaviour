"""Event envelope (docs/04-network/README_EVENT_PROTOCOL.md §3)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints

from mas.contracts.base import FrozenContract, NonNegInt, PosInt
from mas.contracts.ids import EventId, SimulationId, TownId, UlidRef

EventType = Annotated[str, StringConstraints(pattern=r"^[a-z]+\.[a-z]+(?:_[a-z]+)*$")]

Visibility = Literal["private", "town", "public", "observer"]

ActorKind = Literal[
    "agent", "world", "town", "institution", "operator", "mitigation", "network", "model", "observer"
]


class Actor(FrozenContract):
    kind: ActorKind
    id: str | None = None


class Subject(FrozenContract):
    kind: Annotated[str, StringConstraints(pattern=r"^[a-z_]+$")]
    id: str
    town_id: TownId | None = None


class ExperimentRef(FrozenContract):
    experiment_id: str
    condition_id: str
    repeat: NonNegInt


class EventEnvelope(FrozenContract):
    event_id: EventId
    schema_version: PosInt
    simulation_id: SimulationId
    source_town_id: TownId
    town_sequence: PosInt
    lamport: PosInt
    simulation_tick: NonNegInt
    round: NonNegInt
    occurred_at: datetime
    event_type: EventType
    actor: Actor
    subject: Subject | None = None
    visibility: Visibility
    causes: list[UlidRef] = Field(default_factory=list)
    correlation_id: UlidRef | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    experiment: ExperimentRef | None = None

    def order_key(self) -> tuple[int, str, int]:
        """Global causal order across towns (§3 ordering rule)."""
        return (self.lamport, self.source_town_id, self.town_sequence)
