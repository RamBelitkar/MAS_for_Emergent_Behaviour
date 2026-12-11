"""Event log storage (README_DATABASE §9)."""

from __future__ import annotations

import sqlite3

import pytest

from mas.contracts.events.catalogue import TownStarted
from mas.contracts.events.emitted import Emitted
from mas.storage.store import RunRow, TownStore
from mas.town.runtime import EventWriter, snapshot_hash


def _commit(store: TownStore, writer: EventWriter, n: int, tick: int) -> None:
    envs = [
        writer.envelope(Emitted("town.started", TownStarted(runtime_version="0")), tick) for _ in range(n)
    ]
    snap = {"world": {"tick": tick}, "scheduler": {}}
    store.commit(
        envs,
        RunRow(
            "run-01JF3ZQ8K7N2FW9P3GXAQ4HYBR",
            "town-a",
            1,
            "sha256:x",
            "running",
            tick,
            writer.seq,
            writer.lamport,
            snap,
            snapshot_hash(snap),
        ),
    )


def test_events_are_append_only(tmp_path):
    store = TownStore(tmp_path / "t.sqlite")
    writer = EventWriter("run-01JF3ZQ8K7N2FW9P3GXAQ4HYBR", "town-a", 1, 10, 0, 0)
    _commit(store, writer, 3, 1)
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        store.db.execute("UPDATE events SET event_type='x'")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        store.db.execute("DELETE FROM events")
    assert store.sequences() == [1, 2, 3]


def test_commit_roundtrip_and_ids_are_deterministic(tmp_path):
    a = TownStore(tmp_path / "a.sqlite")
    b = TownStore(tmp_path / "b.sqlite")
    for store in (a, b):
        writer = EventWriter("run-01JF3ZQ8K7N2FW9P3GXAQ4HYBR", "town-a", 7, 10, 0, 0)
        _commit(store, writer, 2, 1)
        _commit(store, writer, 2, 2)
    ids_a = [e.event_id for e in a.events()]
    assert ids_a == [e.event_id for e in b.events()]
    assert len(set(ids_a)) == 4
    run = a.run()
    assert run is not None and run.tick == 2 and run.town_sequence == 4
    assert [e.town_sequence for e in a.events(after_seq=2)] == [3, 4]
    assert list(a.events(types=["world.action_accepted"])) == []
