"""Messages of the town service's local API (README_TOWN_RUNTIME §6).

Only the shapes the desktop app depends on are fixed here; endpoints are built in M2.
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


class ControlCommand(Contract):
    action: Literal["start", "pause", "resume", "stop"]
    reason: str | None = Field(default=None, max_length=200)


class StreamMessage(Contract):
    """One message on the ``/stream`` WebSocket."""

    kind: Literal["event", "delta", "status"]
    tick: NonNegInt
    data: dict[str, Any]
