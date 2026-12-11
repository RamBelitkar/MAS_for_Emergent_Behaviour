"""Observer event store (README_OBSERVER_SYSTEM §5-6): every town's events, idempotent by
(simulation, town, town_sequence), plus the observer's own outputs. Only the observer writes it."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS events(
  simulation_id TEXT NOT NULL, town_id TEXT NOT NULL, town_sequence INTEGER NOT NULL,
  event_id TEXT NOT NULL, lamport INTEGER NOT NULL, tick INTEGER NOT NULL, round INTEGER NOT NULL,
  event_type TEXT NOT NULL, actor_id TEXT, subject_id TEXT, envelope TEXT NOT NULL,
  received_at REAL NOT NULL,
  PRIMARY KEY(simulation_id, town_id, town_sequence));
CREATE INDEX IF NOT EXISTS events_by_tick ON events(simulation_id, tick);
CREATE INDEX IF NOT EXISTS events_by_lamport ON events(simulation_id, lamport, town_id, town_sequence);
CREATE TABLE IF NOT EXISTS outputs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, simulation_id TEXT NOT NULL, kind TEXT NOT NULL,
  town_id TEXT, tick INTEGER NOT NULL, data TEXT NOT NULL, created_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS outputs_by_kind ON outputs(simulation_id, kind, id);
CREATE TABLE IF NOT EXISTS links(
  simulation_id TEXT NOT NULL, town_id TEXT NOT NULL, connected INTEGER NOT NULL,
  last_seen REAL NOT NULL, gaps INTEGER NOT NULL DEFAULT 0, batches INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(simulation_id, town_id));
"""


class ObserverStore:
    def __init__(self, path: Path | str) -> None:
        p = Path(path)
        if str(p) != ":memory:":
            p.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(p))
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    # ------------------------------------------------------------------ ingestion
    def last_seq(self, sim: str, town: str) -> int:
        row = self.db.execute(
            "SELECT MAX(town_sequence) FROM events WHERE simulation_id=? AND town_id=?", (sim, town)
        ).fetchone()
        return int(row[0] or 0)

    def add_events(self, sim: str, town: str, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Insert in order; returns the events that were new (duplicates are ignored)."""
        now = time.time()
        fresh = []
        with self.db:
            for e in events:
                cur = self.db.execute(
                    "INSERT OR IGNORE INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        sim,
                        town,
                        e["town_sequence"],
                        e["event_id"],
                        e["lamport"],
                        e["simulation_tick"],
                        e["round"],
                        e["event_type"],
                        (e.get("actor") or {}).get("id"),
                        (e.get("subject") or {}).get("id"),
                        json.dumps(e, separators=(",", ":")),
                        now,
                    ),
                )
                if cur.rowcount:
                    fresh.append(e)
        return fresh

    def link(self, sim: str, town: str, *, connected: bool, gap: bool = False, batch: bool = False) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO links VALUES (?,?,?,?,0,0) ON CONFLICT(simulation_id, town_id) "
                "DO UPDATE SET connected=excluded.connected, last_seen=excluded.last_seen",
                (sim, town, int(connected), time.time()),
            )
            if gap:
                self.db.execute(
                    "UPDATE links SET gaps=gaps+1 WHERE simulation_id=? AND town_id=?", (sim, town)
                )
            if batch:
                self.db.execute(
                    "UPDATE links SET batches=batches+1 WHERE simulation_id=? AND town_id=?", (sim, town)
                )

    # ------------------------------------------------------------------ reads
    def runs(self) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT simulation_id, COUNT(*), MAX(tick), MIN(received_at), MAX(received_at) "
            "FROM events GROUP BY simulation_id ORDER BY MAX(received_at) DESC"
        ).fetchall()
        return [
            {"simulation_id": r[0], "events": r[1], "max_tick": r[2], "first_seen": r[3], "last_seen": r[4]}
            for r in rows
        ]

    def towns(self, sim: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT e.town_id, COUNT(*), MAX(e.tick), MAX(e.town_sequence), MAX(e.received_at), "
            "l.connected, l.gaps, l.batches FROM events e LEFT JOIN links l "
            "ON l.simulation_id=e.simulation_id AND l.town_id=e.town_id "
            "WHERE e.simulation_id=? GROUP BY e.town_id ORDER BY e.town_id",
            (sim,),
        ).fetchall()
        return [
            {
                "town_id": r[0],
                "events": r[1],
                "tick": r[2],
                "last_seq": r[3],
                "last_received": r[4],
                "connected": bool(r[5]),
                "gaps": r[6] or 0,
                "batches": r[7] or 0,
            }
            for r in rows
        ]

    def events(
        self,
        sim: str,
        *,
        town: str | None = None,
        types: list[str] | None = None,
        after_lamport: int = -1,
        limit: int = 500,
        agent: str | None = None,
    ) -> list[dict[str, Any]]:
        q = "SELECT envelope FROM events WHERE simulation_id=? AND lamport>?"
        args: list[Any] = [sim, after_lamport]
        if town:
            q += " AND town_id=?"
            args.append(town)
        if types:
            q += f" AND event_type IN ({','.join('?' * len(types))})"
            args += types
        if agent:
            q += " AND (actor_id=? OR subject_id=?)"
            args += [agent, agent]
        q += " ORDER BY lamport, town_id, town_sequence LIMIT ?"
        args.append(limit)
        return [json.loads(r[0]) for r in self.db.execute(q, args)]

    def all_events(self, sim: str) -> list[dict[str, Any]]:
        """Global order for offline analysis: (round, tick, lamport, town, sequence)."""
        rows = self.db.execute(
            "SELECT envelope FROM events WHERE simulation_id=? "
            "ORDER BY round, tick, lamport, town_id, town_sequence",
            (sim,),
        )
        return [json.loads(r[0]) for r in rows]

    def clear_outputs(self, sim: str) -> None:
        with self.db:
            self.db.execute("DELETE FROM outputs WHERE simulation_id=?", (sim,))

    def add_output(
        self, sim: str, kind: str, tick: int, data: dict[str, Any], town: str | None = None
    ) -> int:
        with self.db:
            cur = self.db.execute(
                "INSERT INTO outputs(simulation_id, kind, town_id, tick, data, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (sim, kind, town, tick, json.dumps(data, separators=(",", ":")), time.time()),
            )
        return int(cur.lastrowid or 0)

    def outputs(self, sim: str, kind: str, *, after_id: int = 0, limit: int = 500) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT id, town_id, tick, data FROM outputs WHERE simulation_id=? AND kind=? AND id>? "
            "ORDER BY id DESC LIMIT ?",
            (sim, kind, after_id, limit),
        ).fetchall()
        return [{"id": r[0], "town_id": r[1], "tick": r[2], **json.loads(r[3])} for r in reversed(rows)]
