"""The net node: one per town (README_PEER_TO_PEER_NETWORK, README_FAULT_TOLERANCE).

* Links: one WebSocket per pair of neighbouring towns; the town with the lower id dials. Both
  ends authenticate with a challenge signed by their Ed25519 key; unknown keys never get a link.
* Delivery: at least once from the durable outbox (retry with exponential backoff until acked),
  processed effectively once (``inbox_processed`` + in-memory pending set), per link in
  ``link_seq`` order with a reorder window.
* The node never touches world state. The town runtime takes delivered bodies with :meth:`due`,
  applies them through the World Engine, records them with :meth:`processed_rows` in the tick's
  transaction and then calls :meth:`acknowledge`. Link changes and network events are collected
  here and logged by the runtime (:meth:`take_link_changes`, :meth:`take_events`).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import secrets
import ssl
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from nacl.signing import VerifyKey
from pydantic import ValidationError
from websockets.asyncio.client import connect
from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.exceptions import WebSocketException

from mas.contracts.config import TownConfig
from mas.contracts.events.catalogue import (
    DuplicateDropped,
    EnvelopeRejected,
    MessageRetried,
    PartitionDetected,
    Reconciled,
)
from mas.contracts.events.emitted import Emitted
from mas.contracts.events.envelope import Actor
from mas.contracts.ids import SIM_EPOCH_MS, new_id
from mas.contracts.net import (
    RELIABLE_KINDS,
    AckBody,
    CrossTownIn,
    CrossTownOut,
    HeartbeatBody,
    Hello,
    LinkStatus,
    NetEnvelope,
    SyncRequestBody,
    SyncResponseBody,
)
from mas.net import signing
from mas.net.discovery import Discovery
from mas.net.faults import FaultLayer
from mas.net.signing import Signer
from mas.net.topology import neighbours
from mas.rng import make_rng
from mas.storage.store import NetStore, OutboxRow, ProcessedRow, TownStore

NET = Actor(kind="network")
MISSED_HEARTBEATS = 3
STOP_TIMEOUT_S = 5.0
DIAL_MAX_S = 10.0


@dataclass
class Peer:
    town_id: str
    url: str | None  # None until mDNS discovery finds it
    key: VerifyKey
    ws: Any = None
    connected: bool = False
    ever_connected: bool = False
    last_seen: float = 0.0
    remote_tick: int | None = None
    remote_name: str | None = None
    expected_seq: int = 1
    buffer: dict[int, NetEnvelope] = field(default_factory=dict)
    retry: dict[str, tuple[int, float]] = field(default_factory=dict)  # envelope id -> (attempt, next)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    resent_on_connect: int = 0
    down_since_tick: int | None = None


@dataclass
class Ready:
    deliver_at: int
    env: NetEnvelope


class NetNode:
    def __init__(
        self,
        cfg: TownConfig,
        *,
        simulation_id: str,
        signer: Signer,
        keys: dict[str, VerifyKey],
        store: TownStore,
        seed: int,
        tick: Callable[[], int],
        run_state: Callable[[], str] = lambda: "running",
        base: Path | None = None,
    ) -> None:
        if cfg.network is None:
            raise ValueError("town has no network section")
        self.cfg = cfg
        self.base = base
        self.net = cfg.network
        self.town_id = cfg.town.town_id
        self.simulation_id = simulation_id
        self.signer = signer
        self.store = NetStore(store)
        self.seed = seed
        self.tick = tick
        self.run_state = run_state
        self.faults = FaultLayer(self.net.fault_injection, seed, self.town_id)
        urls = {p.town_id: p.url for p in self.net.peers}
        self.peers: dict[str, Peer] = {
            t: Peer(t, urls[t], keys[t], expected_seq=self.store.last_processed_seq(t) + 1)
            for t in neighbours(self.town_id, self.net)
            if t in keys
        }
        self._next_seq = {t: self.store.next_link_seq(t) for t in self.peers}
        self._ready: list[Ready] = []
        self._pending_keys: dict[str, set[str]] = {t: set() for t in self.peers}
        self._in_process: list[tuple[CrossTownIn, NetEnvelope]] = []
        self._events: list[Emitted] = []
        self._links: list[tuple[str, bool]] = []
        self._server: Server | None = None
        self._tasks: list[asyncio.Task[Any]] = []
        self._wake = asyncio.Event()
        self._closing = False
        self._ctl = 0
        self._found = asyncio.Event()
        self._discovery: Discovery | None = None
        self._ssl_server, self._ssl_client = self._tls()

    def _tls(self) -> tuple[ssl.SSLContext | None, ssl.SSLContext | None]:
        """Mutual TLS from ``security.tls`` (README_NETWORK_SECURITY §4): both sides present a
        certificate signed by the lab CA. Identity is still the Ed25519 key checked in the Hello."""
        tls = self.cfg.security.tls
        if tls is None:
            return None, None

        def path(p: str) -> str:
            q = Path(p)
            return str(q if q.is_absolute() or self.base is None else self.base / q)

        server = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH, cafile=path(tls.ca))
        server.load_cert_chain(path(tls.cert), path(tls.key))
        server.verify_mode = ssl.CERT_REQUIRED
        client = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=path(tls.ca))
        client.load_cert_chain(path(tls.cert), path(tls.key))
        client.check_hostname = False  # LAN addresses; the peer is identified by its signed Hello
        return server, client

    # ------------------------------------------------------------------ construction
    @classmethod
    def from_config(
        cls,
        cfg: TownConfig,
        *,
        simulation_id: str,
        store: TownStore,
        seed: int,
        tick: Callable[[], int],
        run_state: Callable[[], str] = lambda: "running",
        base: Path | None = None,
        signer: Signer | None = None,
    ) -> NetNode:
        if cfg.network is None:
            raise ValueError("town has no network section")
        key_path = cfg.security.identity_key or f"keys/{cfg.town.town_id}.ed25519"
        path = Path(key_path)
        if not path.is_absolute() and base is not None:
            path = base / path
        signer = signer or Signer.from_file(path)
        wanted = set(neighbours(cfg.town.town_id, cfg.network))
        keys = {
            p.town_id: signing.decode_public(p.public_key, base)
            for p in cfg.network.peers
            if p.town_id in wanted
        }
        return cls(
            cfg,
            simulation_id=simulation_id,
            signer=signer,
            keys=keys,
            store=store,
            seed=seed,
            tick=tick,
            run_state=run_state,
            base=base,
        )

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        listen = self.net.listen
        self._server = await serve(
            self._accept,
            listen.host,
            listen.port,
            max_size=max(self.net.max_envelope_bytes * 2, 1 << 20),
            ssl=self._ssl_server,
        )
        if self.net.discovery == "mdns":
            self._discovery = Discovery(
                self.town_id,
                self.simulation_id,
                listen.host,
                self.listen_port,
                set(self.peers),
                self._discovered,
                scheme="wss" if self._ssl_client else "ws",
            )
            await self._discovery.start()
        self._tasks.append(asyncio.create_task(self._heartbeats(), name=f"{self.town_id}-heartbeat"))
        self._tasks.append(asyncio.create_task(self._sender(), name=f"{self.town_id}-sender"))
        for t in sorted(self.peers):
            if self.town_id < t:
                self._tasks.append(
                    asyncio.create_task(self._dial(self.peers[t]), name=f"{self.town_id}-dial-{t}")
                )

    @property
    def listen_port(self) -> int:
        if self._server is not None:
            for sock in self._server.sockets:
                return int(sock.getsockname()[1])
        return self.net.listen.port

    def _discovered(self, town: str, url: str) -> None:
        peer = self.peers.get(town)
        if peer is not None and peer.url != url:
            peer.url = url
            self._found.set()

    async def stop(self) -> None:
        self._closing = True
        if self._discovery is not None:
            await self._discovery.stop()
            self._discovery = None
        # every step is bounded: a peer that vanished mid-handshake must not keep the town alive
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError, asyncio.TimeoutError, Exception):
                await asyncio.wait_for(task, timeout=STOP_TIMEOUT_S)
        self._tasks = []
        for p in self.peers.values():
            if p.ws is not None:
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(p.ws.close(), timeout=STOP_TIMEOUT_S)
        if self._server is not None:
            self._server.close()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._server.wait_closed(), timeout=STOP_TIMEOUT_S)

    # ------------------------------------------------------------------ runtime interface
    def prepare(self, outs: list[CrossTownOut], tick: int, lamport: int) -> list[OutboxRow]:
        """Signed outbox rows for this tick's requests; the runtime commits them with the tick."""
        rows: list[OutboxRow] = []
        for o in outs:
            if o.to_town not in self.peers:
                continue  # the World Engine only addresses linked towns; ignore anything else
            seq = self._next_seq[o.to_town]
            self._next_seq[o.to_town] = seq + 1
            env = self._envelope(
                o.to_town, o.kind, o.idempotency_key, o.body, tick=tick, lamport=lamport, link_seq=seq
            )
            rows.append(
                OutboxRow(
                    env.envelope_id, o.to_town, seq, o.kind, o.idempotency_key, tick, env.model_dump_json()
                )
            )
        return rows

    def committed(self) -> None:
        """New outbox rows are durable: send them now."""
        self._wake.set()

    def due(self, tick: int) -> list[CrossTownIn]:
        """Inbound bodies whose delivery tick has come, in (delivery tick, town, link order)."""
        now = [r for r in self._ready if r.deliver_at <= tick]
        self._ready = [r for r in self._ready if r.deliver_at > tick]
        now.sort(key=lambda r: (r.deliver_at, r.env.from_town, r.env.link_seq, r.env.idempotency_key))
        out = []
        for r in now:
            item = CrossTownIn(
                from_town=r.env.from_town,
                kind=r.env.kind,  # type: ignore[arg-type]
                idempotency_key=r.env.idempotency_key,
                envelope_id=r.env.envelope_id,
                sender_tick=r.env.sender_tick,
                body=r.env.body,
            )
            self._in_process.append((item, r.env))
            out.append(item)
        return out

    def processed_rows(self, items: list[CrossTownIn], tick: int) -> list[ProcessedRow]:
        envs = {i.envelope_id: e for i, e in self._in_process}
        return [
            ProcessedRow(i.from_town, i.idempotency_key, i.envelope_id, envs[i.envelope_id].link_seq, tick)
            for i in items
        ]

    def acknowledge(self, items: list[CrossTownIn]) -> None:
        """After the commit that recorded ``items``: ack them to their senders."""
        done = {i.envelope_id for i in items}
        keep = []
        for item, env in self._in_process:
            if item.envelope_id in done:
                self._pending_keys[item.from_town].discard(item.idempotency_key)
                self._spawn(self._ack(env))
            else:
                keep.append((item, env))
        self._in_process = keep

    def take_events(self) -> list[Emitted]:
        out, self._events = self._events, []
        return out

    def take_link_changes(self) -> list[tuple[str, bool]]:
        out, self._links = self._links, []
        return out

    def status(self) -> dict[str, LinkStatus]:
        tick = self.tick()
        now = time.monotonic()
        return {
            t: LinkStatus(
                town_id=t,
                state="connected" if p.connected else ("disconnected" if p.ever_connected else "unknown"),
                since_tick=tick,
                remote_tick=p.remote_tick,
                outbox=self.store.pending_count(t),
                last_seen_s=round(now - p.last_seen, 1) if p.ever_connected else None,
                down_since_tick=None if p.connected else p.down_since_tick,
            )
            for t, p in sorted(self.peers.items())
        }

    def peer_ticks(self) -> dict[str, int | None]:
        return {t: p.remote_tick for t, p in sorted(self.peers.items()) if p.connected}

    def announce(self) -> None:
        """Send a heartbeat now (round barrier: tell peers this town reached a round end)."""
        for p in self.peers.values():
            if p.connected:
                self._spawn(self._heartbeat(p))

    # ------------------------------------------------------------------ envelopes
    def _envelope(
        self,
        to_town: str,
        kind: str,
        key: str,
        body: dict[str, Any],
        *,
        tick: int,
        lamport: int = 0,
        link_seq: int = 0,
    ) -> NetEnvelope:
        if link_seq:
            rng = make_rng(self.seed, self.town_id, "envelope", to_town, link_seq)
        else:
            self._ctl += 1
            rng = make_rng(self.seed, self.town_id, "control", to_town, self._ctl, secrets.randbits(32))
        env = NetEnvelope(
            envelope_id=new_id("env", rng, SIM_EPOCH_MS + tick * 1000),
            simulation_id=self.simulation_id,
            from_town=self.town_id,
            to_town=to_town,
            kind=kind,  # type: ignore[arg-type]
            idempotency_key=key,
            sender_tick=tick,
            lamport=lamport,
            link_seq=link_seq,
            body=body,
            sent_at=datetime.now(UTC),
        )
        return signing.sign_envelope(env, self.signer)

    def _control(self, peer: Peer, kind: str, key: str, body: dict[str, Any]) -> NetEnvelope:
        return self._envelope(peer.town_id, kind, key, body, tick=self.tick())

    def _reject(self, from_town: str | None, reason: str) -> None:
        self._events.append(
            Emitted(
                "network.envelope_rejected",
                EnvelopeRejected(from_town=from_town, reason=reason),  # type: ignore[arg-type]
                actor=NET,
                visibility="observer",
            )
        )

    # ------------------------------------------------------------------ sending
    def _spawn(self, coro: Any) -> None:
        task = asyncio.create_task(coro)
        self._tasks.append(task)
        task.add_done_callback(lambda t: self._tasks.remove(t) if t in self._tasks else None)

    async def _raw(self, peer: Peer, ws: Any, text: str, delay: float) -> None:
        if delay > 0:
            await asyncio.sleep(delay)
        async with peer.lock:
            with contextlib.suppress(WebSocketException, OSError, RuntimeError):
                await ws.send(text)

    async def _send(self, peer: Peer, frame: dict[str, Any], *, reliable: bool, ws: Any = None) -> None:
        ws = ws or peer.ws
        if ws is None:
            return
        plan = self.faults.plan(peer.town_id, self.tick(), reliable)
        text = signing.canonical(frame).decode()
        for d in plan.delays:
            if d <= 0:
                await self._raw(peer, ws, text, 0)
            else:
                self._spawn(self._raw(peer, ws, text, d))

    async def _send_env(self, peer: Peer, env: NetEnvelope, *, reliable: bool) -> None:
        await self._send(peer, {"type": "env", "env": env.model_dump(mode="json")}, reliable=reliable)

    async def _ack(self, env: NetEnvelope) -> None:
        peer = self.peers.get(env.from_town)
        if peer is None or not peer.connected:
            return  # the sender resends; the duplicate is re-acked then
        ack = self._control(
            peer,
            "ack",
            f"ack:{env.envelope_id}",
            AckBody(envelope_id=env.envelope_id, idempotency_key=env.idempotency_key).model_dump(),
        )
        await self._send_env(peer, ack, reliable=True)

    async def _heartbeat(self, peer: Peer) -> None:
        tick = self.tick()
        body = HeartbeatBody(
            tick=tick,
            round=tick // self.cfg.simulation.ticks_per_round,
            run_state=self.run_state(),
            outbox_size=self.store.pending_count(peer.town_id),
            display_name=self.cfg.town.display_name,
        )
        hb = self._control(peer, "heartbeat", f"hb:{tick}:{time.monotonic_ns()}", body.model_dump())
        await self._send_env(peer, hb, reliable=False)

    async def _sender(self) -> None:
        """Send unacked outbox envelopes to connected peers; retry with exponential backoff."""
        base = self.net.ack_timeout_s
        cap = self.net.retry.max_s
        while True:
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout=min(0.2, base / 4))
            self._wake.clear()
            now = time.monotonic()
            for peer in list(self.peers.values()):
                if not peer.connected or peer.ws is None:
                    continue
                for env_id, _seq, text in self.store.pending(peer.town_id):
                    attempt, nxt = peer.retry.get(env_id, (0, 0.0))
                    if now < nxt:
                        continue
                    attempt += 1
                    peer.retry[env_id] = (attempt, now + min(cap, base * 2 ** (attempt - 1)))
                    if attempt > 1:
                        self._events.append(
                            Emitted(
                                "network.message_retried",
                                MessageRetried(envelope_id=env_id, attempt=attempt),
                                actor=NET,
                                visibility="observer",
                            )
                        )
                    env = NetEnvelope.model_validate_json(text)
                    await self._send_env(peer, env, reliable=True)

    async def _heartbeats(self) -> None:
        hb = self.net.heartbeat_s
        while True:
            await asyncio.sleep(hb)
            now = time.monotonic()
            for peer in list(self.peers.values()):
                if not peer.connected:
                    continue
                if now - peer.last_seen > MISSED_HEARTBEATS * hb:
                    ws = peer.ws
                    self._down(peer)
                    if ws is not None:
                        with contextlib.suppress(Exception):
                            await ws.close()
                    continue
                await self._heartbeat(peer)

    # ------------------------------------------------------------------ links
    async def _dial(self, peer: Peer) -> None:
        backoff = self.net.retry.base_s
        while not self._closing:
            if self.faults.cut(peer.town_id, self.tick()):
                await asyncio.sleep(min(1.0, self.net.heartbeat_s))
                continue
            if peer.url is None:  # mDNS has not found it yet
                self._found.clear()
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(self._found.wait(), timeout=1.0)
                continue
            try:
                async with connect(
                    peer.url,
                    open_timeout=5,
                    max_size=max(self.net.max_envelope_bytes * 2, 1 << 20),
                    ssl=self._ssl_client if peer.url.startswith("wss://") else None,
                ) as ws:
                    backoff = self.net.retry.base_s
                    await self._session(ws, expected=peer.town_id)
            except (TimeoutError, OSError, WebSocketException):
                pass
            if self._closing:
                return
            await asyncio.sleep(backoff)
            # a peer PC that rebooted is found again within DIAL_MAX_S, however long it was away
            backoff = min(self.net.retry.max_s, DIAL_MAX_S, backoff * 2)

    async def _accept(self, ws: ServerConnection) -> None:
        with contextlib.suppress(WebSocketException, OSError):
            await self._session(ws, expected=None)

    async def _session(self, ws: Any, expected: str | None) -> None:
        """Mutual challenge-response, then envelopes until the socket closes."""
        challenge = secrets.token_hex(16)
        await ws.send(signing.canonical({"type": "challenge", "nonce": challenge}).decode())
        peer: Peer | None = None
        sent_hello = False
        async for raw in ws:
            if len(raw) > max(self.net.max_envelope_bytes, 4096) * 2:
                self._reject(peer.town_id if peer else None, "malformed")
                continue
            try:
                frame = json.loads(raw)
                ftype = frame.get("type")
            except (ValueError, AttributeError):
                self._reject(peer.town_id if peer else None, "malformed")
                continue
            if peer is not None and self.faults.cut(peer.town_id, self.tick()):
                continue  # partitioned: nothing gets through
            if ftype == "challenge" and not sent_hello:
                hello = signing.sign_hello(
                    Hello(
                        town_id=self.town_id,
                        simulation_id=self.simulation_id,
                        nonce=str(frame.get("nonce", ""))[:64],
                    ),
                    self.signer,
                )
                await ws.send(signing.canonical({"type": "hello", "hello": hello.model_dump()}).decode())
                sent_hello = True
            elif ftype == "hello" and peer is None:
                try:
                    hello = Hello.model_validate(frame.get("hello"))
                except ValidationError:
                    self._reject(None, "malformed")
                    return
                cand = self.peers.get(hello.town_id)
                if cand is None or (expected is not None and hello.town_id != expected):
                    self._reject(hello.town_id, "unknown_peer")
                    return
                if hello.simulation_id != self.simulation_id:
                    self._reject(hello.town_id, "wrong_simulation")
                    return
                if hello.nonce != challenge or not signing.verify_hello(hello, cand.key):
                    self._reject(hello.town_id, "bad_signature")
                    return
                if self.faults.cut(cand.town_id, self.tick()):
                    return
                peer = cand
                old = peer.ws
                peer.ws = ws
                if old is not None and old is not ws:
                    with contextlib.suppress(Exception):
                        await old.close()
                self._up(peer)
                await self._send_env(
                    peer,
                    self._control(
                        peer,
                        "sync_request",
                        f"sync:{time.monotonic_ns()}",
                        SyncRequestBody(last_link_seq_received=peer.expected_seq - 1).model_dump(),
                    ),
                    reliable=False,
                )
            elif ftype == "env" and peer is not None:
                await self._on_env(peer, frame.get("env"))
        if peer is not None and peer.ws is ws:
            self._down(peer)

    def _up(self, peer: Peer) -> None:
        peer.connected = True
        peer.ever_connected = True
        peer.down_since_tick = None
        peer.last_seen = time.monotonic()
        peer.retry.clear()  # resend everything unacked now (sync on connect)
        peer.resent_on_connect = self.store.pending_count(peer.town_id)
        for env in peer.buffer.values():  # held for ordering, never delivered: accept the resends
            self._pending_keys[peer.town_id].discard(env.idempotency_key)
        peer.buffer.clear()
        self._links.append((peer.town_id, True))
        self._wake.set()

    def _down(self, peer: Peer) -> None:
        if not peer.connected:
            return
        peer.connected = False
        peer.ws = None
        peer.down_since_tick = self.tick()
        self._links.append((peer.town_id, False))
        lost = sorted(t for t, p in self.peers.items() if not p.connected and p.ever_connected)
        self._events.append(
            Emitted(
                "network.partition_detected",
                PartitionDetected(unreachable_towns=lost),
                actor=NET,
                visibility="observer",
            )
        )

    # ------------------------------------------------------------------ receiving
    async def _on_env(self, peer: Peer, raw: Any) -> None:
        try:
            env = NetEnvelope.model_validate(raw)
        except ValidationError:
            self._reject(peer.town_id, "malformed")
            return
        if env.simulation_id != self.simulation_id:
            self._reject(env.from_town, "wrong_simulation")
            return
        if env.from_town != peer.town_id or env.to_town != self.town_id:
            self._reject(env.from_town, "unknown_peer")
            return
        if not signing.verify_envelope(env, peer.key):
            self._reject(env.from_town, "bad_signature")
            return
        max_age = self.cfg.security.max_age_ticks
        if (
            env.kind in RELIABLE_KINDS
            and peer.remote_tick is not None
            and env.sender_tick + max_age < peer.remote_tick
        ):
            self._reject(env.from_town, "too_old")
            return
        peer.last_seen = time.monotonic()
        if env.kind == "heartbeat":
            hb = HeartbeatBody.model_validate(env.body)
            peer.remote_tick = hb.tick
            peer.remote_name = hb.display_name
            return
        if env.kind == "ack":
            ack = AckBody.model_validate(env.body)
            self.store.ack(ack.envelope_id)
            peer.retry.pop(ack.envelope_id, None)
            return
        if env.kind == "sync_request":
            body = SyncResponseBody(resent=peer.resent_on_connect).model_dump()
            await self._send_env(
                peer,
                self._control(peer, "sync_response", f"syncr:{time.monotonic_ns()}", body),
                reliable=False,
            )
            return
        if env.kind == "sync_response":
            got = SyncResponseBody.model_validate(env.body)
            self._events.append(
                Emitted(
                    "network.reconciled",
                    Reconciled(peer_town_id=peer.town_id, resent=peer.resent_on_connect, received=got.resent),
                    actor=NET,
                    visibility="observer",
                )
            )
            return
        # reliable kinds: communication, trade, migration, news
        key = env.idempotency_key
        if self.store.is_processed(peer.town_id, key):
            self._duplicate(peer.town_id, key)
            await self._ack(env)
            return
        if key in self._pending_keys[peer.town_id]:
            self._duplicate(peer.town_id, key)
            return
        self._pending_keys[peer.town_id].add(key)
        self._order(peer, env)

    def _duplicate(self, town: str, key: str) -> None:
        self._events.append(
            Emitted(
                "network.duplicate_dropped",
                DuplicateDropped(idempotency_key=key, from_town=town),
                actor=NET,
                visibility="observer",
            )
        )

    def _order(self, peer: Peer, env: NetEnvelope) -> None:
        """Release envelopes in link order; hold gaps up to ``reorder_window`` envelopes."""
        seq = env.link_seq
        if seq < peer.expected_seq:
            self._make_ready(env)  # fills a gap that was skipped, or an older resend
            return
        peer.buffer[seq] = env
        if seq != peer.expected_seq and len(peer.buffer) <= self.net.reorder_window:
            return
        if peer.expected_seq not in peer.buffer:
            peer.expected_seq = min(peer.buffer)  # window full: skip the gap, it is processed when it comes
        while peer.expected_seq in peer.buffer:
            self._make_ready(peer.buffer.pop(peer.expected_seq))
            peer.expected_seq += 1

    def _make_ready(self, env: NetEnvelope) -> None:
        delay = self.cfg.communication.cross_town_delay
        deliver_at = max(self.tick() + 1, env.sender_tick + delay)
        self._ready.append(Ready(deliver_at, env))
