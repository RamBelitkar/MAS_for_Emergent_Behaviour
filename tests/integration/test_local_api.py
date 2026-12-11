"""Local API of the town service (README_TOWN_RUNTIME §6, README_NETWORK_SECURITY §10, M5).

A real uvicorn server on 127.0.0.1 in the test's event loop, a mock town behind it.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import uvicorn
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from mas.town.api import create_app
from mas.town.runtime import TownRuntime
from mas.town.service import TownService
from tests.helpers import REPO, TOWN_A, resolved

TOKEN = "test-token-123"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _Server(uvicorn.Server):
    @contextlib.contextmanager
    def capture_signals(self):  # type: ignore[no-untyped-def]
        yield


@contextlib.asynccontextmanager
async def serving(tmp: Path, **kw) -> AsyncIterator[tuple[TownService, str]]:
    rt = TownRuntime.create(resolved(**{"population.count": 6}), tmp / "town.sqlite")
    service = TownService(rt, token=TOKEN, tick_ms=20, **kw)
    port = free_port()
    server = _Server(uvicorn.Config(create_app(service), host="127.0.0.1", port=port, log_level="warning"))
    async with service.running():
        task = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.01)
        try:
            yield service, f"127.0.0.1:{port}"
        finally:
            server.should_exit = True
            await task
    rt.close()


def test_api_requires_token_and_serves_views(tmp_path):
    async def run() -> None:
        async with serving(tmp_path, max_ticks=10_000) as (_service, addr):
            base = f"http://{addr}"
            async with httpx.AsyncClient(base_url=base) as c:
                assert (await c.get("/status")).status_code == 401
                assert (await c.get("/status", headers={"Authorization": "Bearer nope"})).status_code == 401
                c.headers["Authorization"] = f"Bearer {TOKEN}"
                st = (await c.get("/status")).json()
                assert (
                    st["state"] == "created" and st["town_id"] == "town-a" and st["display_name"] == "Ashford"
                )
                agents = (await c.get("/agents")).json()
                assert len(agents) == 6
                one = (await c.get(f"/agents/{agents[0]['agent_id']}")).json()
                assert one["name"] == agents[0]["name"] and "traits" in one
                assert (await c.get("/agents/agent-town-a-999")).status_code == 404
                world = (await c.get("/world")).json()
                assert {loc["location_id"] for loc in world["locations"]} >= {"loc-square", "loc-market"}

                assert (await c.post("/control/start")).json()["state"] == "running"
                await asyncio.sleep(0.5)
                assert (await c.get("/status")).json()["tick"] > 0
                assert (await c.post("/control/pause", json={"reason": "look"})).json()["state"] == "paused"
                t = (await c.get("/status")).json()["tick"]
                await asyncio.sleep(0.3)
                assert (await c.get("/status")).json()["tick"] == t  # pause holds the clock
                assert (await c.post("/control/resume")).json()["state"] == "running"

                events = (
                    await c.get("/events", params={"after_seq": 0, "types": "run.paused,run.resumed"})
                ).json()
                kinds = [e["event_type"] for e in events["events"]]
                assert "run.paused" in kinds and "run.resumed" in kinds
                assert all(e["actor"]["kind"] == "operator" for e in events["events"])
                metrics = (await c.get("/metrics/local")).json()
                assert metrics["agents_active"] == 6 and "gini" not in json.dumps(metrics)

                # live stream: bad token refused, good token gets status, events and deltas
                with pytest.raises(InvalidStatus):
                    async with connect(f"ws://{addr}/stream?token=wrong") as ws:
                        await ws.recv()
                kinds_seen: set[str] = set()
                async with connect(f"ws://{addr}/stream?token={TOKEN}") as ws:
                    while len(kinds_seen) < 3:
                        kinds_seen.add(json.loads(await ws.recv())["kind"])
                assert kinds_seen == {"status", "event", "delta"}
                # the viewer went away; the town keeps running
                t = (await c.get("/status")).json()["tick"]
                await asyncio.sleep(0.4)
                assert (await c.get("/status")).json()["tick"] > t

                assert (await c.post("/control/stop")).json()["state"] == "stopped"
                assert (await c.get("/status")).json()["state"] == "stopped"  # API stays up after stop

    asyncio.run(run())


def test_service_process_keeps_running_without_a_window(tmp_path):
    """The desktop app starts the service as a child; with no window attached it keeps ticking, and
    SIGTERM stops it cleanly with a final checkpoint."""
    port = free_port()
    env = {**os.environ, "MAS_LOCAL_TOKEN": TOKEN}
    cmd = [
        sys.executable, "-m", "mas.town", "--config", str(TOWN_A), "--root", str(REPO / "configs"),
        "--db", str(tmp_path / "t.sqlite"), "--serve", "--api-port", str(port), "--autostart",
        "--tick-ms", "20", "--max-ticks", "100000", "--set", "population.count=4",
    ]  # fmt: skip
    proc = subprocess.Popen(cmd, cwd=REPO, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        headers = {"Authorization": f"Bearer {TOKEN}"}
        deadline = time.monotonic() + 30
        tick = 0
        while time.monotonic() < deadline:
            with contextlib.suppress(httpx.HTTPError):
                tick = httpx.get(f"http://127.0.0.1:{port}/status", headers=headers).json()["tick"]
                if tick > 5:
                    break
            time.sleep(0.2)
        assert tick > 5
        proc.send_signal(signal.SIGTERM)
        out, err = proc.communicate(timeout=30)
        assert proc.returncode == 0, err.decode()[-2000:]
        assert b"stopped at tick" in out
    finally:
        if proc.poll() is None:
            proc.kill()
