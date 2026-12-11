"""Town → observer link end to end (README_OBSERVER_SYSTEM §3-4, M7 gate).

A real mock town pushes over a real WebSocket: nothing lost or duplicated across an observer restart,
an unknown key is refused, and the observer only ever sends challenge / welcome / ack / resend.
"""

from __future__ import annotations

import asyncio
import json
import socket
from pathlib import Path

from observer import crypto
from observer.ingest import Ingest
from observer.store import ObserverStore
from websockets.asyncio.server import ServerConnection

from mas.config.loader import load_town
from mas.net.signing import Signer
from mas.town.observer_link import ObserverLink
from mas.town.runtime import TownRuntime

CONFIGS = Path(__file__).resolve().parents[2] / "configs"
ALLOWED = {"challenge", "welcome", "ack", "resend"}


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _town(tmp: Path) -> TownRuntime:
    res = load_town(
        CONFIGS / "towns" / "town-a.yaml",
        root=CONFIGS,
        sets={"population.agent_kind": "mock", "population.count": 8},
    )
    return TownRuntime.create(res, tmp / "town.db")


def _record_sends(monkeypatch) -> list[str]:
    kinds: list[str] = []
    orig = ServerConnection.send

    async def send(self, message, *a, **kw):  # type: ignore[no-untyped-def]
        kinds.append(json.loads(message)["kind"])
        return await orig(self, message, *a, **kw)

    monkeypatch.setattr(ServerConnection, "send", send)
    return kinds


async def _until(cond, timeout: float = 15.0) -> None:  # type: ignore[no-untyped-def]
    for _ in range(int(timeout / 0.05)):
        if cond():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("timed out")


def test_exactly_once_across_observer_restart(tmp_path, monkeypatch) -> None:
    sent = _record_sends(monkeypatch)
    town_key, obs_key = Signer.generate(), Signer.generate()
    obs_signer = crypto.Signer(obs_key.key)
    store = ObserverStore(str(tmp_path / "observer.sqlite"))
    got: list[int] = []

    def on_events(sim, town, evs):  # type: ignore[no-untyped-def]
        got.extend(e["town_sequence"] for e in evs)

    keys = {"town-a": crypto.decode_public(town_key.public)}
    port = _port()

    async def main() -> None:
        rt = _town(tmp_path)
        link = ObserverLink(
            rt,
            f"ws://127.0.0.1:{port}",
            crypto.decode_public(obs_key.public),
            town_key,
            sample_every=5,
            batch_size=50,
            retry_s=0.2,
        )
        ing = Ingest(store, keys, obs_signer, on_events)
        await ing.start("127.0.0.1", port)
        link.start()
        for _ in range(40):
            await rt.astep()
        await _until(lambda: store.last_seq(rt.simulation_id, "town-a") == rt.store.last_sequence())
        await ing.stop()  # observer goes away; the town keeps running
        for _ in range(40):
            await rt.astep()
        ing = Ingest(store, keys, obs_signer, on_events)
        await ing.start("127.0.0.1", port)
        await _until(lambda: store.last_seq(rt.simulation_id, "town-a") == rt.store.last_sequence())
        total = rt.store.last_sequence()
        assert [e["town_sequence"] for e in store.events(rt.simulation_id, limit=10**6)] == list(
            range(1, total + 1)
        )
        types = {e["event_type"] for e in store.events(rt.simulation_id, limit=10**6)}
        assert "town.state_sampled" in types
        await link.stop()
        await ing.stop()
        rt.close()

    asyncio.run(main())
    assert len(got) == len(set(got)), "an event reached the monitor twice"
    assert set(sent) <= ALLOWED, f"observer sent {set(sent) - ALLOWED}"


def test_unknown_town_key_is_refused(tmp_path) -> None:
    town_key, other, obs_key = Signer.generate(), Signer.generate(), Signer.generate()
    store = ObserverStore(":memory:")
    port = _port()

    async def main() -> None:
        rt = _town(tmp_path)
        link = ObserverLink(
            rt, f"ws://127.0.0.1:{port}", crypto.decode_public(obs_key.public), town_key, retry_s=0.2
        )
        ing = Ingest(
            store,
            {"town-a": crypto.decode_public(other.public)},  # observer expects a different key
            crypto.Signer(obs_key.key),
            lambda *_: None,
        )
        await ing.start("127.0.0.1", port)
        link.start()
        for _ in range(10):
            await rt.astep()
        await _until(lambda: ing.rejected >= 1)
        assert store.last_seq(rt.simulation_id, "town-a") == 0
        assert not link.connected
        await link.stop()
        await ing.stop()
        rt.close()

    asyncio.run(main())


def test_town_refuses_wrong_observer_key(tmp_path) -> None:
    town_key, obs_key, impostor = Signer.generate(), Signer.generate(), Signer.generate()
    store = ObserverStore(":memory:")
    port = _port()

    async def main() -> None:
        rt = _town(tmp_path)
        link = ObserverLink(
            rt, f"ws://127.0.0.1:{port}", crypto.decode_public(obs_key.public), town_key, retry_s=0.2
        )
        ing = Ingest(
            store,
            {"town-a": crypto.decode_public(town_key.public)},
            crypto.Signer(impostor.key),  # signs welcomes with the wrong identity
            lambda *_: None,
        )
        await ing.start("127.0.0.1", port)
        link.start()
        for _ in range(10):
            await rt.astep()
        await asyncio.sleep(1.0)
        assert not link.connected
        assert store.last_seq(rt.simulation_id, "town-a") == 0
        await link.stop()
        await ing.stop()
        rt.close()

    asyncio.run(main())
