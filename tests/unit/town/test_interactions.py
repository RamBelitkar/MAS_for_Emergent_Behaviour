"""Interaction rate of the town screen (README_TOWN_DASHBOARD §3.1)."""

from __future__ import annotations

from mas.contracts.events import EventEnvelope
from mas.contracts.events.envelope import Actor
from mas.storage.store import TownStore
from mas.town.interactions import KINDS, InteractionTracker, pairs
from mas.town.runtime import TownRuntime
from tests.helpers import resolved


def _env(event_type: str, payload: dict, actor: str | None = "agent-town-a-001") -> EventEnvelope:
    # only the fields the counter reads; full envelopes are covered by the mock run below
    return EventEnvelope.model_construct(
        event_type=event_type,
        simulation_tick=30,
        actor=Actor(kind="agent", id=actor) if actor else Actor(kind="world"),
        payload=payload,
    )


A, B, C = "agent-town-a-001", "agent-town-a-002", "agent-town-a-003"


def test_what_counts_as_an_interaction():
    msg = {"message_id": "msg-01KDVDNA00PE0GC7MT1PDQ5G3X", "text": "hi"}
    assert pairs(_env("communication.message_sent", {**msg, "channel": "local", "recipients": [B, C]})) == [
        ("message", A, B, False),
        ("message", A, C, False),
    ]
    # a board post addresses nobody in particular
    assert pairs(_env("communication.message_sent", {**msg, "channel": "town_board", "recipients": []})) == []
    far = _env(
        "communication.message_sent",
        {**msg, "channel": "cross_town_direct", "recipients": ["agent-town-b-001"]},
    )
    assert pairs(far) == [("message", A, "agent-town-b-001", True)]
    trade = {
        "transfers": [
            {"from_id": A, "to_id": B, "items": {"food": 1}},
            {"from_id": B, "to_id": A, "items": {"wood": 2}},
        ]
    }
    assert pairs(_env("trade.committed", trade)) == [("trade", A, B, False)]
    gift = {
        "from_kind": "agent",
        "from_id": A,
        "to_kind": "agent",
        "to_id": B,
        "items": {"food": 1},
        "kind": "gift",
    }
    assert pairs(_env("economy.transfer_made", gift)) == [("gift", A, B, False)]
    assert pairs(_env("economy.transfer_made", {**gift, "kind": "fee", "to_kind": "institution"})) == []
    assert pairs(_env("economy.theft_attempted", {"thief_id": A, "victim_id": C, "items": {"food": 1}})) == [
        ("theft", A, C, False)
    ]


def test_series_from_a_mock_run(tmp_path):
    rt = TownRuntime.create(resolved(**{"population.count": 10}), tmp_path / "town.sqlite")
    for _ in range(120):
        rt.step()
    tracker = InteractionTracker(rt)  # filled from the stored log
    s = tracker.series()
    window = rt.cfg.simulation.ticks_per_day // 2
    assert s.window_ticks == window
    assert len(s.points) == 120 // window
    assert [p.tick for p in s.points] == [i * window for i in range(len(s.points))]
    total = sum(p.interactions for p in s.points)
    assert total > 0, "mock residents talk and trade"
    for p in s.points:
        assert set(p.by_kind) == set(KINDS) and sum(p.by_kind.values()) == p.interactions
        if p.active_residents:
            per_day = rt.cfg.simulation.ticks_per_day / window
            assert abs(p.per_resident_per_day - p.interactions / p.active_residents * per_day) < 1e-3
    # both sides of every interaction count it
    assert sum(r.total for r in s.residents) == 2 * sum(
        len(pairs(e)) for e in TownStore(tmp_path / "town.sqlite", readonly=True).events()
    )
    # kept current from commits after it was created
    before = sum(r.total for r in s.residents)
    for _ in range(48):
        rt.step()
    after = tracker.series()
    assert len(after.points) == (120 + 48) // window
    assert sum(r.total for r in after.residents) >= before
    rt.close()
