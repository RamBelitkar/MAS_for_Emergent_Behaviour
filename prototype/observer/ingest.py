"""Ingestion port (README_OBSERVER_SYSTEM §3-4).

Towns dial in and push signed batches; the observer answers only with ``welcome``, ``ack`` and
``resend`` on that connection. It never opens a connection to a town. Events are validated
against the contracts, checked for continuity of ``town_sequence`` (a gap → ``resend``) and
stored idempotently, so restarts of either side lose and duplicate nothing.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import secrets
from collections.abc import Callable
from typing import Any

from nacl.signing import VerifyKey
from pydantic import ValidationError
from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.exceptions import WebSocketException

from mas.contracts.events.catalogue import EVENT_TYPES
from mas.contracts.events.envelope import EventEnvelope

from .crypto import Signer, canonical, verify
from .store import ObserverStore

PROTOCOL = 1
log = logging.getLogger(__name__)
OnEvents = Callable[[str, str, list[dict[str, Any]]], None]


def _check(msg: dict[str, Any], key: VerifyKey) -> bool:
    body = {k: v for k, v in msg.items() if k != "signature"}
    sig = msg.get("signature")
    if not isinstance(sig, str):
        return False
    ok = verify(key, canonical(body), sig) is True
    return ok


def valid_event(e: dict[str, Any], sim: str, town: str) -> bool:
    try:
        env = EventEnvelope.model_validate(e)
        model = EVENT_TYPES.get(env.event_type)
        if model is not None:
            model.model_validate(env.payload or {})
    except ValidationError:
        return False
    return bool(env.simulation_id == sim and env.source_town_id == town)


class Ingest:
    def __init__(
        self,
        store: ObserverStore,
        keys: dict[str, VerifyKey],
        signer: Signer,
        on_events: OnEvents,
        on_link: Callable[[str, str, bool], None] | None = None,
    ) -> None:
        self.store = store
        self.keys = keys
        self.signer = signer
        self.on_events = on_events
        self.on_link = on_link
        self.server: Server | None = None
        self.rejected = 0
        self.live: dict[tuple[str, str], ServerConnection] = {}
        self.sent_interventions = 0

    async def start(self, host: str, port: int) -> None:
        self.server = await serve(self._session, host, port, max_size=1 << 24)

    @property
    def port(self) -> int:
        assert self.server is not None
        for sock in self.server.sockets:
            return int(sock.getsockname()[1])
        raise RuntimeError("not listening")

    async def stop(self) -> None:
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()

    def send_intervention(self, sim: str, town: str, decision: dict[str, Any]) -> bool:
        """Mitigation (M8, only when enabled): a signed intervention frame on the town's own link."""
        ws = self.live.get((sim, town))
        if ws is None:
            return False
        body = {"kind": "intervention", "simulation_id": sim, **decision, "town_id": town}
        frame = {**body, "signature": self.signer.sign(canonical(body))}
        asyncio.get_running_loop().create_task(ws.send(json.dumps(frame)))
        self.sent_interventions += 1
        return True

    async def _session(self, ws: ServerConnection) -> None:
        nonce = secrets.token_hex(16)
        town = sim = None
        try:
            await ws.send(json.dumps({"kind": "challenge", "nonce": nonce}))
            hello = json.loads(await ws.recv())
            town, sim = hello.get("town_id"), hello.get("simulation_id")
            key = self.keys.get(str(town))
            if (
                hello.get("kind") != "hello"
                or key is None
                or hello.get("nonce") != nonce
                or hello.get("protocol") != PROTOCOL
                or not isinstance(sim, str)
                or not _check(hello, key)
            ):
                self.rejected += 1
                log.warning("observer: rejected a link claiming to be %s", town)
                return
            assert isinstance(town, str)
            last = self.store.last_seq(sim, town)
            body = {
                "kind": "welcome",
                "town_id": town,
                "simulation_id": sim,
                "nonce": hello.get("challenge"),
                "last_seq": last,
            }
            await ws.send(json.dumps({**body, "signature": self.signer.sign(canonical(body))}))
            self.store.link(sim, town, connected=True)
            self.live[(sim, town)] = ws
            if self.on_link:
                self.on_link(sim, town, True)
            async for raw in ws:
                msg = json.loads(raw)
                if (
                    msg.get("kind") != "batch"
                    or msg.get("town_id") != town
                    or msg.get("simulation_id") != sim
                ):
                    continue
                if not _check(msg, key):
                    self.rejected += 1
                    continue
                last = self.store.last_seq(sim, town)
                events = [e for e in msg.get("events", []) if e.get("town_sequence", 0) > last]
                if events and events[0]["town_sequence"] != last + 1:
                    self.store.link(sim, town, connected=True, gap=True)
                    await ws.send(json.dumps({"kind": "resend", "from_seq": last + 1}))
                    continue
                ok = [e for e in events if valid_event(e, sim, town)]
                if len(ok) != len(events):  # never store a malformed event; ask again from the first one
                    self.rejected += len(events) - len(ok)
                    bad = next(e for e in events if e not in ok)
                    ok = [e for e in ok if e["town_sequence"] < bad["town_sequence"]]
                fresh = self.store.add_events(sim, town, ok) if ok else []
                self.store.link(sim, town, connected=True, batch=True)
                if fresh:
                    self.on_events(sim, town, fresh)
                await ws.send(json.dumps({"kind": "ack", "seq": self.store.last_seq(sim, town)}))
        except (WebSocketException, OSError, json.JSONDecodeError):
            pass
        finally:
            if town and sim and isinstance(town, str) and isinstance(sim, str):
                if self.live.get((sim, town)) is ws:
                    del self.live[(sim, town)]
                with contextlib.suppress(Exception):
                    self.store.link(sim, town, connected=False)
                if self.on_link:
                    self.on_link(sim, town, False)
