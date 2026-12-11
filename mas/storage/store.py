"""SQLite store for one town (README_DATABASE).

* ``events`` — the append-only event log; triggers reject UPDATE and DELETE.
* ``run_state`` — one row: the current snapshot (world + agent runtime), committed in the
  same transaction as the events of the tick that produced it. A crash loses at most the
  tick in progress, never leaves state and log out of step.
* ``checkpoints`` — retained snapshots every ``checkpoint_every_ticks``, with their state hash,
  used for restore, forks and replay verification.
* ``memories`` / ``memory_vectors`` — agent memories (README_AGENT_MEMORY §3) and their
  embeddings (float32 blobs), upserted in the same transaction as the tick that changed them.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from mas.contracts.agent import MemoryRecord
from mas.contracts.events import EventEnvelope

SCHEMA_VERSION = 2
UPGRADABLE = {1}  # older versions upgraded in place when opened for writing

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (
  town_sequence   INTEGER PRIMARY KEY,
  event_id        TEXT UNIQUE NOT NULL,
  lamport         INTEGER NOT NULL,
  simulation_tick INTEGER NOT NULL,
  event_type      TEXT NOT NULL,
  schema_version  INTEGER NOT NULL,
  actor_kind TEXT, actor_id TEXT, subject_kind TEXT, subject_id TEXT,
  visibility      TEXT NOT NULL,
  correlation_id  TEXT,
  causes          TEXT,
  payload         TEXT NOT NULL,
  occurred_at     TEXT NOT NULL,
  envelope        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_events_type_tick ON events(event_type, simulation_tick);
CREATE INDEX IF NOT EXISTS ix_events_actor ON events(actor_id, simulation_tick);
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
  BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
  BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TABLE IF NOT EXISTS run_state (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  simulation_id TEXT NOT NULL,
  town_id TEXT NOT NULL,
  seed INTEGER NOT NULL,
  config_hash TEXT NOT NULL,
  run_state TEXT NOT NULL,
  tick INTEGER NOT NULL,
  town_sequence INTEGER NOT NULL,
  lamport INTEGER NOT NULL,
  snapshot TEXT NOT NULL,
  state_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS checkpoints (
  checkpoint_id TEXT PRIMARY KEY,
  tick INTEGER NOT NULL,
  town_sequence INTEGER NOT NULL,
  state_hash TEXT NOT NULL,
  snapshot TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS memories (
  memory_id TEXT PRIMARY KEY,
  agent_id  TEXT NOT NULL,
  tick      INTEGER NOT NULL,
  archived  INTEGER NOT NULL,
  record    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_memories_agent ON memories(agent_id, archived);
CREATE TABLE IF NOT EXISTS memory_vectors (
  vector_id TEXT PRIMARY KEY,
  memory_id TEXT NOT NULL,
  dim       INTEGER NOT NULL,
  data      BLOB NOT NULL
);
"""


@dataclass(frozen=True)
class RunRow:
    simulation_id: str
    town_id: str
    seed: int
    config_hash: str
    run_state: str
    tick: int
    town_sequence: int
    lamport: int
    snapshot: dict[str, Any]
    state_hash: str


@dataclass(frozen=True)
class CheckpointRow:
    checkpoint_id: str
    tick: int
    town_sequence: int
    state_hash: str
    snapshot: dict[str, Any]


class StoreError(RuntimeError):
    pass


class TownStore:
    def __init__(self, path: Path | str, *, readonly: bool = False) -> None:
        self.path = Path(path)
        if readonly:
            self.db = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.db = sqlite3.connect(self.path, isolation_level=None)
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.executescript(SCHEMA)
            self.db.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),)
            )
        found = self.db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        if found is not None and int(found[0]) in UPGRADABLE and not readonly:
            self.db.execute("UPDATE meta SET value=? WHERE key='schema_version'", (str(SCHEMA_VERSION),))
            found = (str(SCHEMA_VERSION),)
        if (
            found is not None
            and int(found[0]) != SCHEMA_VERSION
            and not (readonly and int(found[0]) in UPGRADABLE)
        ):
            raise StoreError(f"{self.path}: schema version {found[0]}, this code needs {SCHEMA_VERSION}")

    def close(self) -> None:
        self.db.close()

    # ------------------------------------------------------------------ writes
    def commit(
        self,
        envelopes: Iterable[EventEnvelope],
        run: RunRow,
        checkpoint: CheckpointRow | None = None,
        memories: Iterable[MemoryRecord] = (),
        vectors: Iterable[tuple[str, str, bytes]] = (),
    ) -> None:
        """Append events, replace the current snapshot and upsert changed memories in one transaction."""
        rows = [_event_row(env) for env in envelopes]
        cur = self.db.cursor()
        cur.execute("BEGIN IMMEDIATE")
        try:
            cur.executemany(
                "INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                rows,
            )
            cur.execute(
                "INSERT OR REPLACE INTO run_state VALUES (1,?,?,?,?,?,?,?,?,?,?)",
                (
                    run.simulation_id,
                    run.town_id,
                    run.seed,
                    run.config_hash,
                    run.run_state,
                    run.tick,
                    run.town_sequence,
                    run.lamport,
                    json.dumps(run.snapshot, sort_keys=True, separators=(",", ":")),
                    run.state_hash,
                ),
            )
            if checkpoint is not None:
                cur.execute(
                    "INSERT INTO checkpoints VALUES (?,?,?,?,?)",
                    (
                        checkpoint.checkpoint_id,
                        checkpoint.tick,
                        checkpoint.town_sequence,
                        checkpoint.state_hash,
                        json.dumps(checkpoint.snapshot, sort_keys=True, separators=(",", ":")),
                    ),
                )
            cur.executemany(
                "INSERT OR REPLACE INTO memories VALUES (?,?,?,?,?)",
                [(m.memory_id, m.agent_id, m.tick, int(m.archived), m.model_dump_json()) for m in memories],
            )
            cur.executemany(
                "INSERT OR REPLACE INTO memory_vectors VALUES (?,?,?,?)",
                [(vid, mid, len(data) // 4, data) for vid, mid, data in vectors],
            )
            cur.execute("COMMIT")
        except BaseException:
            cur.execute("ROLLBACK")
            raise

    # ------------------------------------------------------------------ reads
    def run(self) -> RunRow | None:
        row = self.db.execute(
            "SELECT simulation_id, town_id, seed, config_hash, run_state, tick, town_sequence, lamport, "
            "snapshot, state_hash FROM run_state WHERE id=1"
        ).fetchone()
        if row is None:
            return None
        sim, town, seed, chash, rstate, tick, seq, lamport, snap, shash = row
        return RunRow(sim, town, seed, chash, rstate, tick, seq, lamport, json.loads(snap), shash)

    def last_sequence(self) -> int:
        row = self.db.execute("SELECT COALESCE(MAX(town_sequence), 0) FROM events").fetchone()
        return int(row[0])

    def events(self, after_seq: int = 0, types: Iterable[str] | None = None) -> Iterator[EventEnvelope]:
        sql = "SELECT envelope FROM events WHERE town_sequence > ?"
        args: list[Any] = [after_seq]
        wanted = sorted(set(types or ()))
        if wanted:
            sql += f" AND event_type IN ({','.join('?' * len(wanted))})"
            args += wanted
        for (text,) in self.db.execute(sql + " ORDER BY town_sequence", args):
            yield EventEnvelope.model_validate_json(text)

    def sequences(self) -> list[int]:
        return [int(r[0]) for r in self.db.execute("SELECT town_sequence FROM events ORDER BY town_sequence")]

    def checkpoints(self) -> list[CheckpointRow]:
        rows = self.db.execute(
            "SELECT checkpoint_id, tick, town_sequence, state_hash, snapshot FROM checkpoints ORDER BY tick"
        ).fetchall()
        return [CheckpointRow(r[0], r[1], r[2], r[3], json.loads(r[4])) for r in rows]

    def _has_table(self, name: str) -> bool:
        row = self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
        return row is not None

    def memories(self, agent_id: str | None = None) -> list[MemoryRecord]:
        if not self._has_table("memories"):
            return []
        sql, args = "SELECT record FROM memories", []
        if agent_id is not None:
            sql, args = sql + " WHERE agent_id=?", [agent_id]
        return [
            MemoryRecord.model_validate_json(r[0]) for r in self.db.execute(sql + " ORDER BY memory_id", args)
        ]

    def vectors(self) -> dict[str, np.ndarray]:
        if not self._has_table("memory_vectors"):
            return {}
        return {
            vid: np.frombuffer(data, dtype=np.float32).copy()
            for vid, data in self.db.execute("SELECT vector_id, data FROM memory_vectors ORDER BY vector_id")
        }


def _event_row(env: EventEnvelope) -> tuple[Any, ...]:
    return (
        env.town_sequence,
        env.event_id,
        env.lamport,
        env.simulation_tick,
        env.event_type,
        env.schema_version,
        env.actor.kind,
        env.actor.id,
        env.subject.kind if env.subject else None,
        env.subject.id if env.subject else None,
        env.visibility,
        env.correlation_id,
        json.dumps(env.causes),
        json.dumps(env.payload, sort_keys=True, separators=(",", ":")),
        env.occurred_at.isoformat(),
        env.model_dump_json(),
    )
