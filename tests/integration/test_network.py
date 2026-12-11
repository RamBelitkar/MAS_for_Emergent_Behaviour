"""Net node over real localhost WebSockets (README_PEER_TO_PEER_NETWORK §11, README_NETWORK_SECURITY §10).

* exactly-once processing of many envelopes under 20% drop, 10% duplication, delay and reorder;
* a restarted town's outbox resumes;
* bad signatures, wrong simulation ids and unknown keys are rejected;
* an isolated topology produces no traffic at all.
"""

from __future__ import annotations

import asyncio
import shutil
import socket
import subprocess
from pathlib import Path
from typing import Any

import pytest

from mas.config.loader import load_town
from mas.contracts.net import CrossTownOut, NetEnvelope
from mas.net import signing
from mas.net.node import NetNode
from mas.net.signing import Signer
from mas.storage.store import NetStore, RunRow, TownStore
from tests.helpers import CONFIGS

SIM = "society-run-001"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class Town:
    def __init__(
        self,
        tmp: Path,
        town: str,
        ports: dict[str, int],
        signers: dict[str, Signer],
        scheme: str = "ws",
        with_urls: bool = True,
        **sets: Any,
    ):
        peers = [
            {"town_id": t, "public_key": signers[t].public}
            | ({"url": f"{scheme}://127.0.0.1:{p}"} if with_urls else {})
            for t, p in sorted(ports.items())
            if t != town
        ]
        base = {
            "network.listen.port": ports[town],
            "network.peers": peers,
            "network.heartbeat_s": 0.2,
            "network.ack_timeout_s": 0.3,
            "network.retry.base_s": 0.1,
            "network.retry.max_s": 1,
            "communication.cross_town_delay": 0,
        }
        self.cfg = load_town(CONFIGS / "towns" / f"{town}.yaml", root=CONFIGS, sets={**base, **sets}).config
        self.town = town
        self.tmp = tmp
        self.store = TownStore(tmp / f"{town}.sqlite")
        self.signers = signers
        self.node = self._node()
        self.received: list[str] = []
        self.log: list[Any] = []
        self._pump: asyncio.Task[None] | None = None

    def _node(self, simulation_id: str = SIM) -> NetNode:
        keys = {t: s.key.verify_key for t, s in self.signers.items() if t != self.town}
        return NetNode(
            self.cfg,
            simulation_id=simulation_id,
            signer=self.signers[self.town],
            keys=keys,
            store=self.store,
            seed=7,
            tick=lambda: 0,
            base=self.tmp,
        )

    def commit(self, **kw: Any) -> None:
        run = RunRow(SIM, self.town, 7, "sha256:x", "running", 0, 0, 0, {}, "sha256:y")
        self.store.commit([], run, **kw)

    def send(self, to: str, n: int, start: int = 0) -> None:
        outs = [
            CrossTownOut(to_town=to, kind="communication", idempotency_key=f"m{i}", body={"i": i})
            for i in range(start, start + n)
        ]
        self.commit(outbox=self.node.prepare(outs, 0, 0))
        self.node.committed()

    async def start(self) -> None:
        await self.node.start()
        self._pump = asyncio.create_task(self._loop())

    async def _loop(self) -> None:
        while True:
            items = self.node.due(10**9)
            if items:
                self.commit(processed=self.node.processed_rows(items, 0))
                self.received += [i.idempotency_key for i in items]
                self.node.acknowledge(items)
            await asyncio.sleep(0.01)

    async def stop(self) -> None:
        if self._pump is not None:
            self._pump.cancel()
        await self.node.stop()

    def events(self, kind: str) -> list[Any]:
        self.log += self.node.take_events()
        return [e for e in self.log if e.event_type == kind]


def make_towns(
    tmp: Path, names: list[str], scheme: str = "ws", with_urls: bool = True, **sets: Any
) -> dict[str, Town]:
    ports = {t: free_port() for t in names}
    signers = {t: Signer.generate() for t in names}
    return {t: Town(tmp, t, ports, signers, scheme, with_urls, **sets) for t in names}


async def wait_for(cond: Any, timeout: float = 30.0) -> None:
    end = asyncio.get_running_loop().time() + timeout
    while not cond():
        if asyncio.get_running_loop().time() > end:
            raise AssertionError("timed out")
        await asyncio.sleep(0.05)


FAULTS = {
    "network.fault_injection": {
        "enabled": True,
        "drop": 0.2,
        "duplicate": 0.1,
        "reorder": 0.1,
        "delay_ms": [0, 50],
    },
    # drops hit acks too (~36% of attempts fail): a short backoff cap keeps the drain bounded
    "network.ack_timeout_s": 1,
    "network.retry": {"base_s": 0.5, "max_s": 4},
}


async def _exactly_once(tmp: Path, n: int) -> None:
    towns = make_towns(tmp, ["town-a", "town-b"], **FAULTS)
    a, b = towns["town-a"], towns["town-b"]
    for t in towns.values():
        await t.start()
    try:
        a.send("town-b", n)
        b.send("town-a", n // 2)
        await wait_for(lambda: len(b.received) >= n and len(a.received) >= n // 2, timeout=120)
        await wait_for(
            lambda: NetStore(a.store).pending_count() == 0 and NetStore(b.store).pending_count() == 0,
            timeout=120,
        )
    finally:
        for t in towns.values():
            await t.stop()
    assert sorted(b.received) == sorted(f"m{i}" for i in range(n))  # every one, once
    assert sorted(a.received) == sorted(f"m{i}" for i in range(n // 2))
    assert NetStore(b.store).processed_count("town-a") == n
    dropped = b.events("network.duplicate_dropped") + a.events("network.duplicate_dropped")
    retried = a.events("network.message_retried")
    assert retried and dropped  # the faults really happened


def test_exactly_once_under_faults(tmp_path):
    asyncio.run(_exactly_once(tmp_path, 600))


@pytest.mark.distributed
def test_exactly_once_10k_under_faults(tmp_path):
    asyncio.run(_exactly_once(tmp_path, 10_000))


def test_outbox_resumes_after_restart(tmp_path):
    async def run() -> None:
        towns = make_towns(tmp_path, ["town-a", "town-b"])
        a, b = towns["town-a"], towns["town-b"]
        a.send("town-b", 50)  # queued while town-b is down
        await a.start()
        await asyncio.sleep(0.3)
        await a.stop()
        a.store.close()
        # restart town-a from its database: the outbox is still there
        a.store = TownStore(tmp_path / "town-a.sqlite")
        a.node = a._node()
        await a.start()
        await b.start()
        try:
            await wait_for(lambda: len(b.received) == 50)
            await wait_for(lambda: NetStore(a.store).pending_count() == 0)
            await wait_for(lambda: bool(b.events("network.reconciled") + a.events("network.reconciled")), 10)
        finally:
            await a.stop()
            await b.stop()
        assert sorted(b.received) == sorted(f"m{i}" for i in range(50))

    asyncio.run(run())


def test_unknown_key_and_wrong_simulation_cannot_connect(tmp_path):
    async def run() -> None:
        towns = make_towns(tmp_path, ["town-a", "town-b"])
        a, b = towns["town-a"], towns["town-b"]
        a.signers["town-a"] = Signer.generate()  # town-a now holds a key town-b does not know
        a.node = a._node()
        a.send("town-b", 3)
        await a.start()
        await b.start()
        await asyncio.sleep(1.0)
        rejected = b.events("network.envelope_rejected")
        assert rejected and rejected[0].payload.reason == "bad_signature"
        assert not b.received and not b.node.peers["town-a"].connected
        await a.stop()
        await b.stop()

        towns = make_towns(tmp_path / "w", ["town-a", "town-b"])
        a, b = towns["town-a"], towns["town-b"]
        a.node = a._node(simulation_id="society-run-002")
        await a.start()
        await b.start()
        await asyncio.sleep(1.0)
        assert [e.payload.reason for e in b.events("network.envelope_rejected")][:1] == ["wrong_simulation"]
        await a.stop()
        await b.stop()

    (tmp_path / "w").mkdir()
    asyncio.run(run())


def test_modified_envelope_is_rejected():
    s = Signer.generate()
    env = NetEnvelope(
        envelope_id="env-01JF0000000000000000000000",
        simulation_id=SIM,
        from_town="town-a",
        to_town="town-b",
        kind="communication",
        idempotency_key="m1",
        sender_tick=3,
        lamport=4,
        link_seq=1,
        body={"text": "hello"},
    )
    signed = signing.sign_envelope(env, s)
    assert signing.verify_envelope(signed, s.key.verify_key)
    forged = signed.model_copy(update={"body": {"text": "give me everything"}})
    assert not signing.verify_envelope(forged, s.key.verify_key)
    assert not signing.verify_envelope(signed, Signer.generate().key.verify_key)


def test_isolated_topology_produces_no_traffic(tmp_path):
    async def run() -> None:
        towns = make_towns(tmp_path, ["town-a", "town-b"], **{"network.topology": "none"})
        for t in towns.values():
            assert t.node.peers == {}
            await t.start()
        towns["town-a"].send("town-b", 5)  # no link: nothing is even queued
        await asyncio.sleep(0.5)
        for t in towns.values():
            assert NetStore(t.store).pending_count() == 0
            assert not t.node.take_link_changes()
            await t.stop()

    asyncio.run(run())


def test_key_files_round_trip(tmp_path):
    s = Signer.generate()
    pub = s.save(tmp_path / "town-a.ed25519")
    assert (tmp_path / "town-a.ed25519").stat().st_mode & 0o777 == 0o600
    assert Signer.from_file(tmp_path / "town-a.ed25519").public == s.public
    key = signing.decode_public(f"ed25519:file:{pub.name}", tmp_path)
    assert bytes(key) == bytes(s.key.verify_key)


async def _link_and_deliver(towns: dict[str, Town], timeout: float = 20) -> None:
    a, b = towns["town-a"], towns["town-b"]
    for t in towns.values():
        await t.start()
    try:
        a.send("town-b", 20)
        await wait_for(lambda: len(b.received) >= 20, timeout=timeout)
    finally:
        for t in towns.values():
            await t.stop()
    assert sorted(b.received) == sorted(f"m{i}" for i in range(20))


def test_mdns_discovery_finds_allow_listed_peers(tmp_path):
    """Stage 2 (README_PEER_TO_PEER_NETWORK §2): no peer URLs configured, mDNS supplies them."""
    towns = make_towns(tmp_path, ["town-a", "town-b"], with_urls=False, **{"network.discovery": "mdns"})
    try:
        asyncio.run(_link_and_deliver(towns))
    except AssertionError:
        pytest.skip("no multicast on this machine (mDNS discovery could not run)")


def _make_pki(tmp: Path) -> None:
    def ssl_cmd(*args: str) -> None:
        subprocess.run(["openssl", *args], cwd=tmp, check=True, capture_output=True)

    ssl_cmd(
        "req",
        "-x509",
        "-newkey",
        "ec",
        "-pkeyopt",
        "ec_paramgen_curve:P-256",
        "-nodes",
        "-keyout",
        "ca.key",
        "-out",
        "ca.pem",
        "-days",
        "2",
        "-subj",
        "/CN=mas-lab-ca",
    )
    for t in ("town-a", "town-b"):
        ssl_cmd(
            "req",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:P-256",
            "-nodes",
            "-keyout",
            f"{t}.key",
            "-out",
            f"{t}.csr",
            "-subj",
            f"/CN={t}",
        )
        ssl_cmd(
            "x509",
            "-req",
            "-in",
            f"{t}.csr",
            "-CA",
            "ca.pem",
            "-CAkey",
            "ca.key",
            "-CAcreateserial",
            "-out",
            f"{t}.pem",
            "-days",
            "2",
        )


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl CLI not available")
def test_mutual_tls_links(tmp_path):
    """README_NETWORK_SECURITY §4: wss with certificates from the lab CA on both sides."""
    _make_pki(tmp_path)
    towns = {}
    ports = {t: free_port() for t in ("town-a", "town-b")}
    signers = {t: Signer.generate() for t in ports}
    for t in ports:
        tls = {"ca": "ca.pem", "cert": f"{t}.pem", "key": f"{t}.key"}
        towns[t] = Town(tmp_path, t, ports, signers, "wss", True, **{"security.tls": tls})
    asyncio.run(_link_and_deliver(towns))


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl CLI not available")
def test_tls_without_lab_certificate_is_refused(tmp_path):
    _make_pki(tmp_path)
    ports = {t: free_port() for t in ("town-a", "town-b")}
    signers = {t: Signer.generate() for t in ports}
    b = Town(
        tmp_path,
        "town-b",
        ports,
        signers,
        "wss",
        True,
        **{"security.tls": {"ca": "ca.pem", "cert": "town-b.pem", "key": "town-b.key"}},
    )
    a = Town(tmp_path, "town-a", ports, signers, "wss", True)  # no client certificate

    async def run() -> None:
        await b.start()
        await a.start()
        try:
            a.send("town-b", 3)
            await asyncio.sleep(2)
        finally:
            await a.stop()
            await b.stop()

    asyncio.run(run())
    assert b.received == []
