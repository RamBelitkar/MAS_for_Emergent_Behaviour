from __future__ import annotations

import re

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import TypeAdapter, ValidationError

from mas.contracts.ids import ULID_RE, AgentId, EventId, InstitutionId, TownId, new_id, new_ulid
from mas.rng import derive_seed, make_rng


@given(st.integers(min_value=0, max_value=2**48 - 1), st.integers(min_value=0, max_value=2**32))
def test_ulid_format_and_determinism(ts, seed):
    a = new_ulid(make_rng(seed, "ids"), ts)
    b = new_ulid(make_rng(seed, "ids"), ts)
    assert a == b
    assert re.fullmatch(ULID_RE, a)


def test_ulid_sorts_by_time():
    rng = make_rng(1, "ids")
    earlier, later = new_ulid(rng, 1_000), new_ulid(rng, 2_000)
    assert earlier < later


def test_ulid_rejects_out_of_range_timestamp():
    with pytest.raises(ValueError):
        new_ulid(timestamp_ms=2**48)


@pytest.mark.parametrize(
    ("adapter", "good", "bad"),
    [
        (TownId, ["town-a", "town-north-2"], ["town-", "Town-a", "a"]),
        (AgentId, ["agent-town-a-014", "agent-town-north-2-001"], ["agent-town-a-14", "agent-a-001"]),
        (EventId, [new_id("evt")], ["evt-123", "msg-" + new_ulid()]),
        (InstitutionId, ["inst-town-a-" + new_ulid()], ["inst-" + new_ulid()]),
    ],
)
def test_id_patterns(adapter, good, bad):
    ta = TypeAdapter(adapter)
    for value in good:
        ta.validate_python(value)
    for value in bad:
        with pytest.raises(ValidationError):
            ta.validate_python(value)


def test_derived_streams_are_independent_and_stable():
    assert derive_seed(1, "town-a", "weather") == derive_seed(1, "town-a", "weather")
    assert derive_seed(1, "town-a", "weather") != derive_seed(1, "town-b", "weather")
    assert derive_seed(1, "ab") != derive_seed(1, "a", "b")  # separator matters
    x = make_rng(7, "town-a", "scheduler").random(5)
    y = make_rng(7, "town-a", "scheduler").random(5)
    assert (x == y).all()
