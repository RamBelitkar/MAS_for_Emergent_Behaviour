"""Named registry of top-level contracts.

Used by the docs example check (``<!-- contract: Name -->`` annotations) and by the JSON
Schema export for the desktop app.
"""

from __future__ import annotations

from pydantic import BaseModel

from mas.contracts.actions import ActionProposal, ActionRequest, Outcome
from mas.contracts.agent import (
    AgentBundle,
    AgentIdentity,
    MemoryRecord,
    ModelResponse,
    ObservationPacket,
    RelationshipAssessment,
)
from mas.contracts.api import (
    AgentDetail,
    AgentSummary,
    ControlCommand,
    EventsPage,
    InteractionSeries,
    LocalMetrics,
    StreamMessage,
    TownStatus,
    WorldView,
)
from mas.contracts.config import ExperimentConfig, ModelProfile, ObserverConfig, TownConfig
from mas.contracts.events import EVENT_TYPES, EventEnvelope
from mas.contracts.net import NetEnvelope

CONTRACTS: dict[str, type[BaseModel]] = {
    "ActionRequest": ActionRequest,
    "ActionProposal": ActionProposal,
    "Outcome": Outcome,
    "AgentIdentity": AgentIdentity,
    "AgentBundle": AgentBundle,
    "ObservationPacket": ObservationPacket,
    "ModelResponse": ModelResponse,
    "MemoryRecord": MemoryRecord,
    "RelationshipAssessment": RelationshipAssessment,
    "EventEnvelope": EventEnvelope,
    "TownStatus": TownStatus,
    "ControlCommand": ControlCommand,
    "StreamMessage": StreamMessage,
    "AgentSummary": AgentSummary,
    "AgentDetail": AgentDetail,
    "WorldView": WorldView,
    "LocalMetrics": LocalMetrics,
    "InteractionSeries": InteractionSeries,
    "EventsPage": EventsPage,
    "NetEnvelope": NetEnvelope,
    "TownConfig": TownConfig,
    "ModelProfile": ModelProfile,
    "ExperimentConfig": ExperimentConfig,
    "ObserverConfig": ObserverConfig,
}


def event_payload_contracts() -> dict[str, type[BaseModel]]:
    """``event.<type>`` -> payload model, for schema export."""
    return {f"event.{name}": model for name, model in EVENT_TYPES.items()}
