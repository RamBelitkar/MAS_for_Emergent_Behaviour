"""Town → observer event push (README_OBSERVER_SYSTEM §3-4).

The town **dials out** to the observer and pushes signed batches of its committed events; the
observer answers only with acks and resend requests on that same connection. The observer never
opens a connection to a town, so it adds no inbound traffic to towns.

Protocol (JSON text frames, Ed25519 signatures over canonical JSON of every other field)::

    observer → town   {kind: challenge, nonce}
    town → observer   {kind: hello, town_id, simulation_id, protocol, nonce, challenge, signature}
    observer → town   {kind: welcome, town_id, simulation_id, nonce, last_seq, signature}
    town → observer   {kind: batch, town_id, simulation_id, from_seq, to_seq, events[], signature}
    observer → town   {kind: ack, seq} | {kind: resend, from_seq}
    observer → town   {kind: intervention, ..., signature}   only when the observer's mitigation is
                      enabled; the town applies it only if its config allows the type (M8)

Towns keep every event, so the observer's ``last_seq`` in the welcome is the resume point and
nothing has to be stored on the town side.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import secrets
import time
from pathlib import Path
from typing import Any

from nacl.signing import VerifyKey
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from mas.contracts.api import ObserverLinkView
from mas.net.signing import Signer, canonical, verify
from mas.town.runtime import TownRuntime
from mas.town.sample import sample

PROTOCOL = 1
MAX_RETRY_S = 10.0
log = logging.getLogger(__name__)


def signed(body: dict[str, Any], signer: Signer) -> dict[str, Any]:
    return {**body, "signature": signer.sign(canonical(body))}


def check(msg: dict[str, Any], key: VerifyKey) -> bool:
    body = {k: v for k, v in msg.items() if k != "signature"}
    sig = msg.get("signature")
    return isinstance(sig, str) and verify(key, canonical(body), sig)


class ObserverLink:
    def __init__(
        self,
        rt: TownRuntime,
        url: str,
        observer_key: VerifyKey,
        signer: Signer,
        *,
        sample_every: int = 10,
        batch_size: int = 500,
        retry_s: float = 1.0,
    ) -> None:
        self.rt = rt
        self.url = url
        self.key = observer_key
        self.signer = signer
        self.batch_size = batch_size
        self.retry_s = retry_s
        self.acked = 0
        self.connected = False
        self.last_contact: float | None = None  # monotonic time of the last frame from the observer
        self.down_since_tick: int | None = rt.tick  # not connected yet
        self._wake = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._map_sent = False
        rt.sample_every = sample_every
        rt.sampler = self._sample
        # interventions (M8) arrive only on this authenticated link; the handler applies the
        # town's own opt-in (mitigation.allowed_types, empty by default) before anything happens
        from mas.town.mitigation import MitigationHandler

        rt.mitigation = MitigationHandler(rt)
        self.interventions = 0
        rt.on_commit.append(lambda _envs, _tick: self._wake.set())

    def _sample(self) -> Any:
        em = sample(self.rt, with_map=not self._map_sent)
        self._map_sent = True
        return em

    @classmethod
    def from_args(
        cls, rt: TownRuntime, url: str, key_spec: str, *, base: Path, sample_every: int
    ) -> ObserverLink:
        from mas.net import signing

        cfg = rt.cfg
        key_path = Path(cfg.security.identity_key or f"keys/{cfg.town.town_id}.ed25519")
        if not key_path.is_absolute():
            key_path = base / key_path
        return cls(
            rt,
            url,
            signing.decode_public(key_spec, base),
            Signer.from_file(key_path),
            sample_every=sample_every,
        )

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop(), name="observer-link")

    async def stop(self) -> None:
        if self._task is not None:
            # last push of whatever was committed before the stop
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._drained(), timeout=30)
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task

    async def _drained(self) -> None:
        while self.connected and self.acked < self.rt.store.last_sequence():
            self._wake.set()
            await asyncio.sleep(0.05)

    def view(self) -> ObserverLinkView:
        """Link state for the local API: the town keeps running and keeps its events either way."""
        last = self.rt.store.last_sequence()
        contact = self.last_contact
        return ObserverLinkView(
            state="connected" if self.connected else "disconnected",
            delivered_seq=self.acked,
            behind=max(0, last - self.acked),
            last_contact_s=None if contact is None else round(time.monotonic() - contact, 1),
            down_since_tick=None if self.connected else self.down_since_tick,
        )

    async def _loop(self) -> None:
        delay = self.retry_s
        while True:
            try:
                async with connect(self.url, open_timeout=5, max_size=1 << 24) as ws:
                    await self._session(ws)
            except (OSError, TimeoutError, WebSocketException, ValueError) as exc:
                log.info("observer link: %s", exc)
            if self.connected or self.down_since_tick is None:
                self.down_since_tick = self.rt.tick
                delay = self.retry_s
            self.connected = False
            await asyncio.sleep(delay)
            delay = min(MAX_RETRY_S, delay * 2)  # observer away for long: retry every 10 s

    async def _session(self, ws: Any) -> None:
        rt = self.rt
        first = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
        if first.get("kind") != "challenge":
            raise ValueError("observer did not send a challenge")
        mine = secrets.token_hex(16)
        await ws.send(
            json.dumps(
                signed(
                    {
                        "kind": "hello",
                        "town_id": rt.town_id,
                        "simulation_id": rt.simulation_id,
                        "protocol": PROTOCOL,
                        "nonce": first["nonce"],
                        "challenge": mine,
                    },
                    self.signer,
                )
            )
        )
        welcome = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
        if (
            welcome.get("kind") != "welcome"
            or welcome.get("nonce") != mine
            or welcome.get("town_id") != rt.town_id
            or not check(welcome, self.key)
        ):
            raise ValueError("observer welcome not valid (wrong key or replay)")
        self.acked = int(welcome.get("last_seq", 0))
        self.connected = True
        self.down_since_tick = None
        self.last_contact = time.monotonic()
        sent = self.acked
        reader = asyncio.create_task(self._acks(ws))
        try:
            while True:
                if reader.done():
                    reader.result()  # surface the connection error
                    return
                if self._resend is not None:
                    sent, self._resend = self._resend - 1, None
                events = rt.store.page(sent, [], self.batch_size)
                if not events:
                    self._wake.clear()
                    with contextlib.suppress(asyncio.TimeoutError):
                        await asyncio.wait_for(self._wake.wait(), timeout=1.0)
                    continue
                batch = signed(
                    {
                        "kind": "batch",
                        "town_id": rt.town_id,
                        "simulation_id": rt.simulation_id,
                        "from_seq": events[0].town_sequence,
                        "to_seq": events[-1].town_sequence,
                        "events": [e.model_dump(mode="json") for e in events],
                    },
                    self.signer,
                )
                await ws.send(json.dumps(batch))
                sent = events[-1].town_sequence
                # flow control: at most a few batches ahead of the acks
                while sent - self.acked > 4 * self.batch_size and not reader.done():
                    await asyncio.sleep(0.02)
        finally:
            reader.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await reader

    _resend: int | None = None

    async def _acks(self, ws: Any) -> None:
        async for raw in ws:
            self.last_contact = time.monotonic()
            msg = json.loads(raw)
            if msg.get("kind") == "ack":
                self.acked = max(self.acked, int(msg["seq"]))
            elif msg.get("kind") == "resend":
                self._resend = int(msg["from_seq"])
                self._wake.set()
            elif msg.get("kind") == "intervention":
                self._intervention(msg)

    def _intervention(self, msg: dict[str, Any]) -> None:
        rt = self.rt
        if (
            msg.get("town_id") != rt.town_id
            or msg.get("simulation_id") != rt.simulation_id
            or not check(msg, self.key)
            or rt.mitigation is None
        ):
            log.warning("observer link: ignored an intervention frame that is not for this run or not signed")
            return
        self.interventions += 1
        accepted, reason = rt.mitigation.submit(msg)
        log.info("observer link: intervention %s %s (%s)", msg.get("intervention_id"), accepted, reason)
