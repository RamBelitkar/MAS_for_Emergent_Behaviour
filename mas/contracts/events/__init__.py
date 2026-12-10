"""Events: envelope, catalogue, validation and upgraders (README_EVENT_PROTOCOL)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from mas.contracts.events.catalogue import CURRENT_SCHEMA_VERSION, EVENT_TYPES, Payload
from mas.contracts.events.envelope import EventEnvelope

__all__ = [
    "CURRENT_SCHEMA_VERSION",
    "EVENT_TYPES",
    "EventEnvelope",
    "EventValidationError",
    "Payload",
    "register_upgrader",
    "validate_event",
]

Upgrader = Callable[[dict[str, Any]], dict[str, Any]]
_UPGRADERS: dict[tuple[str, int], Upgrader] = {}


class EventValidationError(ValueError):
    """Unknown event type, unknown schema version, or invalid payload."""


def register_upgrader(event_type: str, from_version: int) -> Callable[[Upgrader], Upgrader]:
    """Register a function that turns a version-N payload into a version-(N+1) payload."""

    def deco(fn: Upgrader) -> Upgrader:
        key = (event_type, from_version)
        if key in _UPGRADERS:
            raise ValueError(f"upgrader for {key} already registered")
        _UPGRADERS[key] = fn
        return fn

    return deco


def validate_event(raw: dict[str, Any] | EventEnvelope) -> tuple[EventEnvelope, Payload]:
    """Validate an envelope and its payload; upgrade old payload versions.

    Readers must reject unknown types and versions rather than guess (§6).
    """
    env = raw if isinstance(raw, EventEnvelope) else EventEnvelope.model_validate(raw)
    model = EVENT_TYPES.get(env.event_type)
    if model is None:
        raise EventValidationError(f"unknown event type {env.event_type!r}")
    current = CURRENT_SCHEMA_VERSION[env.event_type]
    if env.schema_version > current:
        raise EventValidationError(
            f"{env.event_type} schema_version {env.schema_version} is newer than supported {current}"
        )
    payload = dict(env.payload)
    version = env.schema_version
    while version < current:
        upgrader = _UPGRADERS.get((env.event_type, version))
        if upgrader is None:
            raise EventValidationError(f"no upgrader for {env.event_type} v{version}")
        payload = upgrader(payload)
        version += 1
    try:
        parsed = model.model_validate(payload)
    except ValueError as exc:  # pydantic.ValidationError is a ValueError
        raise EventValidationError(f"invalid payload for {env.event_type}: {exc}") from exc
    if version != env.schema_version:
        env = env.model_copy(update={"payload": parsed.model_dump(mode="json"), "schema_version": version})
    return env, parsed
