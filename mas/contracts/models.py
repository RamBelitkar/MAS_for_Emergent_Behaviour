"""Model-layer contracts: requests to and answers from language-model servers.

Sources: README_AGENT_MODEL_ROUTING §4, §8-9. The router (``mas.models``) and the agents
(``mas.agents``) exchange only these shapes.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from mas.contracts.base import Contract, NonNegInt, PosInt


class ChatMessage(Contract):
    role: Literal["system", "user", "assistant"]
    content: str


class GenerateRequest(Contract):
    messages: list[ChatMessage] = Field(min_length=1)
    json_schema: dict[str, Any] | None = None  # constrained output where the provider supports it
    temperature: float = Field(default=0.7, ge=0, le=2)
    top_p: float = Field(default=0.9, gt=0, le=1)
    max_tokens: PosInt = 600
    seed: int | None = None
    timeout_s: float = Field(default=60, gt=0)
    context_window: PosInt | None = None


class GenerateResult(Contract):
    text: str
    prompt_tokens: NonNegInt = 0
    completion_tokens: NonNegInt = 0
    latency_ms: NonNegInt = 0


class ModelInfo(Contract):
    """What a profile's server reports about its model; recorded at run start (§8)."""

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


class CallRecord(Contract):
    """Telemetry for one model call attempt; becomes a ``model.call_completed`` event."""

    profile_id: str
    provider: str
    model: str
    digest: str | None = None
    purpose: str
    prompt_tokens: NonNegInt = 0
    completion_tokens: NonNegInt = 0
    latency_ms: NonNegInt = 0
    queue_wait_ms: NonNegInt = 0
    attempt: PosInt = 1
    success: bool
    error_class: str | None = None
