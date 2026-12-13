"""Town runtime acceptance (README_TOWN_RUNTIME §11, README_REPRODUCIBILITY, M2 gate)."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import sys
import time

import pytest

from mas.contracts.events import validate_event
from mas.storage.store import StoreError, TownStore
from mas.town.replay import RUNTIME_TYPES, verify
from mas.town.runtime import TownRuntime
from mas.world import invariants
from mas.world.state import WorldState
from tests.helpers import CONFIGS, REPO, TOWN_A, resolved


def _run(db, ticks, **sets):
    rt = TownRuntime.create(resolved(**sets), db)
    asyncio.run(rt.run(max_ticks=ticks, tick_ms=0))
    rt.close()
    return TownStore(db, readonly=True)


def _world_events(store):
    return [
        (
            e.simulation_tick,
            e.event_type,
            e.actor,
            e.subject,
            e.correlation_id,
            json.dumps(e.payload, sort_keys=True),
        )
        for e in store.events()
        if e.event_type not in RUNTIME_TYPES and not e.event_type.startswith(("town.", "run."))
    ]


def test_headless_1000_ticks_20_mock_agents(tmp_path):
    sets = {"population.count": 20}
    store = _run(tmp_path / "t.sqlite", 1000, **sets)
    run = store.run()
    assert run is not None and run.tick == 1000 and run.run_state == "stopped"
    seqs = store.sequences()
    assert seqs == list(range(1, len(seqs) + 1))  # no gaps, no duplicates
    kinds = set()
    for env in store.events():
        validate_event(env)  # every logged event matches its contract
        kinds.add(env.event_type)
    for expected in (
        "world.agent_moved",
        "economy.order_filled",
        "trade.committed",
        "communication.message_read",
        "economy.item_produced",
        "town.checkpoint_saved",
        # M4: groups form, decide and enforce rules without anyone being told to
        "institution.founded",
        "governance.proposal_decided",
        "governance.rule_enacted",
        "governance.sanction_applied",
        "relationship.acquainted",
    ):
        assert expected in kinds
    state = WorldState.model_validate(run.snapshot["world"])
    assert invariants.check(state, resolved(**sets).config) == []
    report = verify(store, resolved(**sets))
    assert report.ok, report.mismatches
    assert report.states_compared >= 20


def test_same_seed_gives_identical_event_log(tmp_path):
    a = _run(tmp_path / "a.sqlite", 300)
    b = _run(tmp_path / "b.sqlite", 300)
    strip = lambda s: [(e.event_id, e.event_type, e.simulation_tick, e.payload) for e in s.events()]  # noqa: E731
    assert strip(a) == strip(b)
    c = _run(tmp_path / "c.sqlite", 300, **{"simulation.seed": 99})
    assert _world_events(c) != _world_events(a)


def test_kill_minus_nine_then_resume_matches_uninterrupted_run(tmp_path):
    ticks = 400
    reference = _run(tmp_path / "ref.sqlite", ticks)

    db = tmp_path / "crash.sqlite"
    cmd = [
        sys.executable,
        "-m",
        "mas.town",
        "--config",
        str(TOWN_A),
        "--root",
        str(CONFIGS),
        "--db",
        str(db),
        "--quiet",
    ]
    proc = subprocess.Popen([*cmd, "--max-ticks", str(ticks), "--tick-ms", "5"], cwd=REPO)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        time.sleep(0.05)
        if db.exists():
            try:
                row = TownStore(db, readonly=True).run()
            except Exception:
                continue
            if row is not None and row.tick >= 120:
                break
    os.kill(proc.pid, signal.SIGKILL)
    proc.wait()
    crashed_at = TownStore(db, readonly=True).run().tick
    assert 120 <= crashed_at < ticks

    subprocess.run([*cmd, "--resume", "--max-ticks", str(ticks), "--tick-ms", "0"], cwd=REPO, check=True)
    resumed = TownStore(db, readonly=True)
    seqs = resumed.sequences()
    assert seqs == list(range(1, len(seqs) + 1))
    assert _world_events(resumed) == _world_events(reference)
    assert resumed.run().snapshot["world"] == reference.run().snapshot["world"]
    started = [e for e in resumed.events(types=["town.started"])]
    assert len(started) == 2 and started[1].payload["resumed_from"] is not None
    assert verify(resumed, resolved()).ok


def test_pause_holds_the_clock(tmp_path):
    async def scenario():
        rt = TownRuntime.create(resolved(), tmp_path / "p.sqlite")
        task = asyncio.create_task(rt.run(max_ticks=10_000, tick_ms=1))
        while rt.tick < 20:
            await asyncio.sleep(0.005)
        rt.pause("test")
        held = rt.tick
        await asyncio.sleep(0.1)
        assert rt.tick in (held, held + 1)  # a tick already in progress may finish
        held = rt.tick
        await asyncio.sleep(0.1)
        assert rt.tick == held
        rt.resume("test")
        while rt.tick < held + 5:
            await asyncio.sleep(0.005)
        rt.request_stop()
        await task
        rt.close()

    asyncio.run(scenario())
    store = TownStore(tmp_path / "p.sqlite", readonly=True)
    kinds = [e.event_type for e in store.events()]
    assert "run.paused" in kinds and "run.resumed" in kinds and kinds[-1] == "town.stopped"
    paused = next(e for e in store.events(types=["run.paused"]))
    resumed = next(e for e in store.events(types=["run.resumed"]))
    between = [
        e for e in store.events(after_seq=paused.town_sequence) if e.town_sequence < resumed.town_sequence
    ]
    assert between == []  # no world events while paused


def test_resume_refuses_changed_config_and_existing_run(tmp_path):
    db = tmp_path / "x.sqlite"
    _run(db, 5)
    with pytest.raises(StoreError, match="config changed"):
        TownRuntime.open(resolved(**{"needs.hunger_rate": 0.02}), db)
    with pytest.raises(StoreError, match="already holds a run"):
        TownRuntime.create(resolved(), db)
