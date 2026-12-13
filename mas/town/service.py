"""The town service: runtime + local API + net node in one process (README_TOWN_RUNTIME §2, §6-7).

``python -m mas.town --serve`` runs this. The run starts on ``POST /control/start`` (or at once
with ``--autostart``) and keeps going whether or not a desktop window is connected. After the run
has stopped the API stays up (read-only) until the process is told to exit, unless
``--exit-when-stopped``. With ``--exit-with-parent`` the service stops when the process that
started it (the desktop app) goes away.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import secrets
import time
from collections.abc import AsyncIterator, Callable
from typing import Any

from mas.contracts.api import ObserverLinkView
from mas.contracts.events import EventEnvelope
from mas.contracts.events.catalogue import RunControl, TownStalled
from mas.contracts.events.emitted import Emitted
from mas.net.node import NetNode
from mas.town.runtime import OPERATOR, TOWN, TownRuntime

STREAM_QUEUE = 2000


class TownService:
    def __init__(
        self,
        rt: TownRuntime,
        *,
        max_ticks: int | None = None,
        tick_ms: int | None = None,
        token: str | None = None,
        net: NetNode | None = None,
        exit_when_stopped: bool = False,
        exit_with_parent: bool = False,
    ) -> None:
        self.rt = rt
        self.max_ticks = max_ticks
        self.tick_ms = tick_ms
        self.token = token or secrets.token_urlsafe(32)
        self.net = net
        self.exit_when_stopped = exit_when_stopped
        self.exit_with_parent = exit_with_parent or rt.cfg.runtime.exit_with_parent
        self.run_task: asyncio.Task[int] | None = None
        self.shutdown = asyncio.Event()
        self.stalled_since: float | None = None
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._parent = os.getppid()
        self.error: str | None = None
        # set by the observer link when there is one; read by the local API (connectivity banner)
        self.observer_view: Callable[[], ObserverLinkView] | None = None
        rt.on_commit.append(self._on_commit)
        if net is not None:
            rt.attach_net(net)

    # ------------------------------------------------------------------ run control (§3)
    @property
    def state(self) -> str:
        return self.rt.run_state

    def start(self, reason: str | None = None) -> str:
        if self.run_task is None:
            if self.rt.run_state in ("stopped", "failed"):
                return self.rt.run_state
            # logged as run.resumed (reason "start"); run.started is the experiment runner's manifest event
            self.rt._pending.append(
                Emitted("run.resumed", RunControl(reason=reason or "start"), actor=OPERATOR)
            )
            self.rt.run_state = "running"
            self.run_task = asyncio.create_task(self._run(), name="town-run")
            return "running"
        if self.rt.run_state == "paused":
            self.rt.resume(reason)
        return self.rt.run_state

    async def _run(self) -> int:
        try:
            return await self.rt.run(max_ticks=self.max_ticks, tick_ms=self.tick_ms)
        except Exception as exc:  # the run failed: keep the API up so the UI can show it
            self.rt.run_state = "failed"
            self.error = f"{type(exc).__name__}: {exc}"[:500]
            raise
        finally:
            self._broadcast({"kind": "status", "tick": self.rt.tick, "data": {"state": self.rt.run_state}})
            if self.exit_when_stopped:
                self.shutdown.set()

    def pause(self, reason: str | None = None) -> str:
        self.rt.pause(reason)
        return self.rt.run_state

    def resume(self, reason: str | None = None) -> str:
        self.rt.resume(reason)
        return self.rt.run_state

    async def stop(self, reason: str | None = None) -> str:
        if self.run_task is None:
            if self.rt.run_state == "created":
                self.rt.stop(reason or "stopped before start")
            return self.rt.run_state
        if self.rt.run_state == "paused":
            self.rt.resume("stopping")
        self.rt.run_state = "stopping"
        self.rt.request_stop()
        with contextlib.suppress(Exception):
            await self.run_task
        return self.rt.run_state

    # ------------------------------------------------------------------ live stream
    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=STREAM_QUEUE)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(q)

    def _broadcast(self, msg: dict[str, Any]) -> None:
        for q in list(self._subscribers):
            if q.full():  # a slow client: drop its backlog and tell it to reload
                while not q.empty():
                    q.get_nowait()
                q.put_nowait({"kind": "status", "tick": self.rt.tick, "data": {"resync": True}})
            q.put_nowait(msg)

    def _on_commit(self, envelopes: list[EventEnvelope], tick: int) -> None:
        if not self._subscribers:
            return
        for env in envelopes:
            self._broadcast({"kind": "event", "tick": tick, "data": env.model_dump(mode="json")})
        from mas.town.views import agent_summaries

        self._broadcast(
            {
                "kind": "delta",
                "tick": tick,
                "data": {"agents": [a.model_dump(mode="json") for a in agent_summaries(self.rt)]},
            }
        )

    # ------------------------------------------------------------------ health (§7)
    async def watchdog(self) -> None:
        limit = self.rt.cfg.runtime.watchdog_s
        while True:
            await asyncio.sleep(min(5.0, limit / 4))
            if self.rt.run_state != "running":
                self.stalled_since = None
                continue
            idle = time.monotonic() - self.rt.last_tick_at
            if idle > limit and self.stalled_since is None:
                self.stalled_since = self.rt.last_tick_at
                pending = sorted(t.get_name() for t in asyncio.all_tasks() if not t.done())[:20]
                self.rt.alerts.append(
                    Emitted(
                        "town.stalled",
                        TownStalled(seconds_since_tick=round(idle, 1), pending_tasks=pending),
                        actor=TOWN,
                        visibility="observer",
                    )
                )
            elif idle <= limit:
                self.stalled_since = None

    async def watch_parent(self) -> None:
        while True:
            await asyncio.sleep(2)
            if os.getppid() != self._parent:
                await self.stop("the desktop app that started this town exited")
                self.shutdown.set()
                return

    @contextlib.asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        """Start the net node and background tasks; on exit stop the run and everything else."""
        tasks = [asyncio.create_task(self.watchdog(), name="watchdog")]
        if self.exit_with_parent:
            tasks.append(asyncio.create_task(self.watch_parent(), name="parent-watch"))
        if self.net is not None:
            await self.net.start()
        try:
            yield
        finally:
            await self.stop("service shutting down")
            for t in tasks:
                t.cancel()
            for t in tasks:
                with contextlib.suppress(asyncio.CancelledError):
                    await t
            if self.net is not None:
                await self.net.stop()
