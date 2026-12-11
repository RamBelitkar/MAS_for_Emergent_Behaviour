"""Three towns as three processes on one machine (README_DISTRIBUTED_ARCHITECTURE §10, M6 acceptance).

With 20% drops, 10% duplicates, delays and reordering, and town-c cut off for a stretch of ticks:
* every cross-town transaction applies at most once in each town and both sides agree;
* no resource is created: across the three towns, imports equal exports plus what is still in
  envelopes not yet processed by their receiver;
* each town's own invariants hold and its log replays to the same state;
* the partitioned town notices the cut, rejoins and reconciles.
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import pytest

from mas.config.loader import load_town
from mas.contracts.net import NetEnvelope
from mas.net.signing import Signer
from mas.storage.store import TownStore
from mas.town.replay import verify
from mas.world import invariants
from mas.world.state import WorldState
from tests.helpers import CONFIGS, REPO

TOWNS = ["town-a", "town-b", "town-c"]
RUN_ID = "society-run-001-it"
TICKS = 150


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def town_sets(town: str, ports: dict[str, int], keys: Path) -> dict[str, Any]:
    return {
        "population.count": 10,
        "network.listen.port": ports[town],
        "network.peers": [
            {"town_id": t, "url": f"ws://127.0.0.1:{ports[t]}", "public_key": f"ed25519:file:{keys / t}.pub"}
            for t in TOWNS
            if t != town
        ],
        "security.identity_key": str(keys / f"{town}.ed25519"),
        "network.heartbeat_s": 0.1,
        "network.ack_timeout_s": 0.2,
        "network.retry": {"base_s": 0.1, "max_s": 1},
        "network.road_closed_after": 8,
        "network.fault_injection": {
            "enabled": True,
            "drop": 0.2,
            "duplicate": 0.1,
            "reorder": 0.1,
            "delay_ms": [0, 80],
            "partitions": [{"from_tick": 50, "to_tick": 90, "towns": ["town-c"]}],
        },
        "sync.price_news_every": 12,
        "distributed.round_timeout_s": 5,
        "economy.cross_town_transport_ticks": 2,
        "communication.board_visibility": "always",  # so mock agents meet people from elsewhere
    }


def _cmd(town: str, db: Path, sets: dict[str, Any]) -> list[str]:
    cmd = [
        sys.executable, "-m", "mas.town", "--config", str(CONFIGS / "towns" / f"{town}.yaml"),
        "--root", str(CONFIGS), "--db", str(db), "--network", "--run-id", RUN_ID,
        "--max-ticks", str(TICKS), "--tick-ms", "40",
    ]  # fmt: skip
    for k, v in sets.items():
        cmd += ["--set", f"{k}={json.dumps(v)}"]
    return cmd


def _in_flight(stores: dict[str, TownStore]) -> dict[str, Counter[str]]:
    """Items inside trade/migration envelopes their receiver has not processed yet, per resource."""
    out: dict[str, Counter[str]] = defaultdict(Counter)
    for town, store in stores.items():
        for (text,) in store.db.execute("SELECT envelope FROM outbox"):
            env = NetEnvelope.model_validate_json(text)
            done = (
                stores[env.to_town]
                .db.execute(
                    "SELECT 1 FROM inbox_processed WHERE from_town=? AND idempotency_key=?",
                    (town, env.idempotency_key),
                )
                .fetchone()
            )
            if done:
                continue
            body = env.body
            if env.kind == "trade" and body["step"] == "commit":
                out["all"].update(body["offer"])
            elif env.kind == "trade" and body["step"] == "commit_ack":
                out["all"].update(body["request"])
            elif env.kind == "migration" and body["step"] == "commit":
                out["all"].update(body.get("carried") or {})
    return out


@pytest.mark.distributed
def test_three_towns_with_faults_and_partition(tmp_path):
    import os

    if os.environ.get("KEEP_TMP"):
        tmp_path = Path(os.environ["KEEP_TMP"])
        tmp_path.mkdir(parents=True, exist_ok=True)
    keys = tmp_path / "keys"
    for t in TOWNS:
        Signer.generate().save(keys / f"{t}.ed25519")
    ports = {t: free_port() for t in TOWNS}
    sets = {t: town_sets(t, ports, keys) for t in TOWNS}
    procs = {
        t: subprocess.Popen(
            _cmd(t, tmp_path / f"{t}.sqlite", sets[t]),
            cwd=REPO,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        for t in TOWNS
    }
    for t, p in procs.items():
        _out, err = p.communicate(timeout=240)
        assert p.returncode == 0, f"{t}: {err.decode()[-3000:]}"

    stores = {t: TownStore(tmp_path / f"{t}.sqlite", readonly=True) for t in TOWNS}
    worlds = {t: WorldState.model_validate(s.run().snapshot["world"]) for t, s in stores.items()}  # type: ignore[union-attr]
    for t in TOWNS:
        resolved = load_town(CONFIGS / "towns" / f"{t}.yaml", root=CONFIGS, sets=sets[t])
        assert invariants.check(worlds[t], resolved.config) == [], t
        report = verify(stores[t], resolved)
        assert report.ok, (t, report.mismatches)

    # cross-town traffic really happened
    counts = {t: Counter(e.event_type for e in s.events()) for t, s in stores.items()}
    delivered = sum(c["network.envelope_delivered"] for c in counts.values())
    assert delivered > 20, counts
    assert sum(len(w.xtrades) for w in worlds.values()) >= 2, "no cross-town trade was tried"
    assert sum(c["network.duplicate_dropped"] for c in counts.values()) > 0
    assert sum(c["network.message_retried"] for c in counts.values()) > 0

    # no resource created: imports = exports + still in flight, per resource, across all towns
    flight = _in_flight(stores)["all"]
    imported: Counter[str] = Counter()
    exported: Counter[str] = Counter()
    for w in worlds.values():
        for res, causes in w.created.items():
            imported[res] += causes.get("import", 0)
        for res, causes in w.destroyed.items():
            exported[res] += causes.get("export", 0)
    for res in set(imported) | set(exported) | set(flight):
        assert imported[res] + flight[res] == exported[res], (res, imported, exported, flight)

    # each trade applied at most once per town, and settled transactions agree on both sides
    for t, s in stores.items():
        per_tx = Counter(
            e.correlation_id for e in s.events(types=["trade.committed"]) if e.payload.get("cross_town")
        )
        assert all(n == 1 for n in per_tx.values()), (t, per_tx)
    for w in worlds.values():
        for tx, x in w.xtrades.items():
            other = worlds[x.peer_town].xtrades.get(tx)
            if other is None:
                continue
            settled = {x.status, other.status} <= {"done", "aborted", "committed"}
            if settled and "aborted" in {x.status, other.status}:
                assert x.status == other.status == "aborted", (tx, x.status, other.status)

    # the partition: town-c lost its links, the others saw it, and all rejoined and reconciled
    c_events = list(stores["town-c"].events(types=["network.peer_disconnected", "network.peer_connected"]))
    kinds = [e.event_type for e in c_events]
    assert "network.peer_disconnected" in kinds
    last_down = max(i for i, k in enumerate(kinds) if k == "network.peer_disconnected")
    assert "network.peer_connected" in kinds[last_down:]
    assert counts["town-c"]["network.reconciled"] + counts["town-a"]["network.reconciled"] > 0
    for s in stores.values():
        s.close()
