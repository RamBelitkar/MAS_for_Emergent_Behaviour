"""A town PC goes down in the middle of a run and comes back (README_FAULT_TOLERANCE §8).

Three towns as three processes. town-b is killed with SIGKILL (no final checkpoint, like a power
cut) and restarted with ``--resume`` a few seconds later:
* town-a and town-c keep running on their own while town-b is away (their clocks advance);
* they notice the loss (``network.partition_detected``) and the reconnection;
* town-b resumes from its last checkpoint: its event log has no gap and no duplicate sequence
  numbers, and it replays to the same state;
* town-b catches up (runs without clock pacing while behind) and every town reaches the end;
* everything queued for town-b while it was down is delivered once it is back.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from mas.config.loader import load_town
from mas.net.signing import Signer
from mas.storage.store import TownStore
from mas.town.replay import verify
from tests.helpers import CONFIGS, REPO
from tests.integration.test_three_towns import TOWNS, free_port, town_sets

RUN_ID = "society-run-002-it"
TICKS = 240
KILL_AT = 70


def _cmd(town: str, db: Path, sets: dict[str, Any], *, resume: bool = False) -> list[str]:
    cmd = [
        sys.executable, "-m", "mas.town", "--config", str(CONFIGS / "towns" / f"{town}.yaml"),
        "--root", str(CONFIGS), "--db", str(db), "--network", "--max-ticks", str(TICKS), "--tick-ms", "40",
    ]  # fmt: skip
    cmd += ["--resume"] if resume else ["--run-id", RUN_ID]
    for k, v in sets.items():
        cmd += ["--set", f"{k}={json.dumps(v)}"]
    return cmd


def _tick(db: Path) -> int:
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=1)
        try:
            row = con.execute("SELECT MAX(simulation_tick) FROM events").fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return -1
    return int(row[0] or 0)


def _wait(cond: Any, timeout: float, what: str) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for {what}")


@pytest.mark.distributed
def test_town_killed_and_resumed_rejoins_and_catches_up(tmp_path):
    keys = tmp_path / "keys"
    for t in TOWNS:
        Signer.generate().save(keys / f"{t}.ed25519")
    ports = {t: free_port() for t in TOWNS}
    sets = {t: town_sets(t, ports, keys) for t in TOWNS}
    for t in TOWNS:
        sets[t]["network.fault_injection"] = {"enabled": False}
        sets[t]["simulation.checkpoint_every_ticks"] = 25
    dbs = {t: tmp_path / f"{t}.sqlite" for t in TOWNS}
    logs = {t: (tmp_path / f"{t}.log").open("wb") for t in TOWNS}

    def spawn(t: str, resume: bool = False) -> subprocess.Popen[bytes]:
        return subprocess.Popen(
            _cmd(t, dbs[t], sets[t], resume=resume), cwd=REPO, stdout=logs[t], stderr=logs[t]
        )

    procs = {t: spawn(t) for t in TOWNS}
    try:
        _wait(lambda: _tick(dbs["town-b"]) >= KILL_AT, 120, f"town-b to reach tick {KILL_AT}")
        procs["town-b"].kill()  # power cut: no final checkpoint
        procs["town-b"].wait(timeout=10)
        a_at_kill = _tick(dbs["town-a"])
        b_at_kill = _tick(dbs["town-b"])
        # the others keep going on their own
        _wait(lambda: _tick(dbs["town-a"]) >= a_at_kill + 40, 60, "town-a to run on alone")
        _wait(lambda: _tick(dbs["town-c"]) >= a_at_kill + 30, 60, "town-c to run on alone")
        a_before_back = _tick(dbs["town-a"])
        procs["town-b"] = spawn("town-b", resume=True)
        for t, p in procs.items():
            p.wait(timeout=240)
            assert p.returncode == 0, f"{t}: {(tmp_path / f'{t}.log').read_text()[-3000:]}"
    finally:
        for p in procs.values():
            if p.poll() is None:
                p.kill()
        for fh in logs.values():
            fh.close()

    assert a_before_back > b_at_kill + 20, "town-a did not keep running while town-b was down"
    stores = {t: TownStore(dbs[t], readonly=True) for t in TOWNS}
    for t in TOWNS:
        assert _tick(dbs[t]) >= TICKS - 1, (t, _tick(dbs[t]))

    # town-b: continuous log, replays exactly after the crash
    seqs = [e.town_sequence for e in stores["town-b"].events()]
    assert seqs == list(range(1, len(seqs) + 1))
    resolved = load_town(CONFIGS / "towns" / "town-b.yaml", root=CONFIGS, sets=sets["town-b"])
    report = verify(stores["town-b"], resolved)
    assert report.ok, report.mismatches

    # the others noticed the loss and the return
    for t in ("town-a", "town-c"):
        types = Counter(e.event_type for e in stores[t].events())
        assert types["network.partition_detected"] >= 1, (t, types)
        connected = [
            e
            for e in stores[t].events(types=["network.peer_connected"])
            if e.payload.get("peer_town_id") == "town-b"
        ]
        assert len(connected) >= 2, f"{t}: town-b connected {len(connected)} times (expected a reconnection)"

    # what was queued for town-b while it was away reached it
    for t in ("town-a", "town-c"):
        late = (
            stores[t]
            .db.execute(
                "SELECT COUNT(*) FROM outbox WHERE to_town='town-b' AND acked=0 AND created_tick < ?",
                (TICKS - 30,),
            )
            .fetchone()[0]
        )
        assert late == 0, f"{t}: {late} envelopes for town-b never acknowledged"
