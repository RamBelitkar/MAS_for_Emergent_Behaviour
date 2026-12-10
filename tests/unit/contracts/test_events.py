from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from mas.contracts import events as ev
from mas.contracts.events import EventValidationError, validate_event
from mas.contracts.ids import new_id


def envelope(event_type="trade.proposal_sent", payload=None, **kw):
    data = {
        "event_id": new_id("evt"),
        "schema_version": 1,
        "simulation_id": "society-run-001",
        "source_town_id": "town-a",
        "town_sequence": 1,
        "lamport": 1,
        "simulation_tick": 0,
        "round": 0,
        "occurred_at": datetime(2026, 12, 9, tzinfo=UTC).isoformat(),
        "event_type": event_type,
        "actor": {"kind": "agent", "id": "agent-town-a-001"},
        "visibility": "public",
        "payload": payload
        if payload is not None
        else {"offered": {"food": 2}, "requested": {"wood": 1}, "expires_at_tick": 10},
    }
    data.update(kw)
    return data


def test_valid_event():
    env, payload = validate_event(envelope())
    assert payload.offered == {"food": 2}  # type: ignore[attr-defined]
    assert env.order_key() == (1, "town-a", 1)


def test_unknown_type_and_future_version_rejected():
    with pytest.raises(EventValidationError, match="unknown event type"):
        validate_event(envelope("trade.something_odd", {}))
    with pytest.raises(EventValidationError, match="newer than supported"):
        validate_event(envelope(schema_version=2))


def test_invalid_payload_rejected():
    with pytest.raises(EventValidationError, match="invalid payload"):
        validate_event(envelope(payload={"offered": {"food": 0}, "requested": {}, "expires_at_tick": 1}))


def test_envelope_is_immutable_and_strict():
    env, _ = validate_event(envelope())
    with pytest.raises(ValidationError):
        env.lamport = 5  # type: ignore[misc]
    with pytest.raises(ValidationError):
        ev.EventEnvelope.model_validate({**envelope(), "extra": 1})


def test_upgrader_chain(monkeypatch):
    monkeypatch.setitem(ev.CURRENT_SCHEMA_VERSION, "town.tick_advanced", 2)
    monkeypatch.setattr(ev, "_UPGRADERS", {})

    @ev.register_upgrader("town.tick_advanced", 1)
    def _v1_to_v2(p):
        return {**p, "round": p.get("round", 0)}

    env, payload = validate_event(envelope("town.tick_advanced", {"tick": 5}, schema_version=1))
    assert env.schema_version == 2
    assert payload.round == 0  # type: ignore[attr-defined]
    with pytest.raises(ValueError, match="already registered"):
        ev.register_upgrader("town.tick_advanced", 1)(_v1_to_v2)


def test_every_payload_model_has_a_json_schema():
    for name, model in ev.EVENT_TYPES.items():
        assert model.model_json_schema(), name
