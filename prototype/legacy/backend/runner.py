"""Wires one game together: world -> event log -> monitor -> listeners (UI).

The monitor receives a copy of each world event and nothing else; its commands
go back to the world through World.submit_command.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

from .config import GameSettings
from .monitor import Monitor
from .world import World

DATA = Path(__file__).resolve().parent.parent / "data"


class EventLog:
    def __init__(self, path: Path = DATA / "events.db"):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS games(id TEXT PRIMARY KEY, started REAL, settings TEXT, label TEXT);
            CREATE TABLE IF NOT EXISTS events(game_id TEXT, seq INTEGER, ts REAL, round INTEGER,
                source TEXT, type TEXT, data TEXT, PRIMARY KEY(game_id, seq));
        """)

    def new_game(self, game_id: str, settings: GameSettings, label: str = ""):
        with self.lock:
            self.db.execute("INSERT INTO games VALUES (?,?,?,?)", (game_id, time.time(), json.dumps(settings.to_dict()), label))
            self.db.commit()

    def add(self, ev: dict):
        with self.lock:
            self.db.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?)",
                            (ev["game_id"], ev["seq"], ev["ts"], ev.get("round", 0), ev["source"], ev["type"], json.dumps(ev)))
            if ev["type"] in ("round_end", "game_end"):
                self.db.commit()


class Game:
    def __init__(self, settings: GameSettings, log: EventLog | None, listener: Callable[[dict], None] | None = None,
                 label: str = ""):
        self.id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        self.settings = settings
        self.log = log
        self.listener = listener
        self.events: list[dict] = []
        self.seq = 0
        self.lock = threading.Lock()
        self.world = World(settings, self._from_world)
        self.monitor = Monitor(self._from_monitor, self.world.submit_command)
        if log:
            log.new_game(self.id, settings, label)
        self.thread: threading.Thread | None = None

    def _record(self, ev: dict) -> dict:
        with self.lock:
            self.seq += 1
            ev = {"game_id": self.id, "seq": self.seq, "ts": time.time(), **ev}
            self.events.append(ev)
        if self.log:
            self.log.add(ev)
        if self.listener:
            self.listener(ev)
        return ev

    def _from_world(self, ev: dict):
        ev = self._record(ev)
        t0 = time.perf_counter()
        self.monitor.on_event(ev)
        cost_ms = (time.perf_counter() - t0) * 1000
        if ev["type"] == "round_end":   # monitor overhead, measured per round
            self._record({"type": "monitor_cost", "round": ev["round"], "source": "monitor", "ms": round(cost_ms, 3)})

    def _from_monitor(self, ev: dict):
        self._record(ev)

    def start(self):
        self.thread = threading.Thread(target=self.world.run, daemon=True)
        self.thread.start()

    def run_blocking(self):
        self.world.run()

    @property
    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive())
