"""Observer API (README_OBSERVER_SYSTEM §9): read-only, 127.0.0.1 only. Also serves the dashboard."""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .monitor import Monitor

LOCAL = {"127.0.0.1", "::1", "localhost", "testclient"}
KINDS = {"metrics", "pattern", "prediction", "prediction_scored", "attribution", "recommendation"}


def create_app(monitor: Monitor, dist: Path | None = None) -> FastAPI:
    app = FastAPI(title="MAS observer", docs_url=None, redoc_url=None)
    store = monitor.store
    subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    def push(msg: dict[str, Any]) -> None:
        for q in list(subscribers):
            with contextlib.suppress(asyncio.QueueFull):
                q.put_nowait(msg)

    monitor.listeners.append(push)

    @app.middleware("http")
    async def local_only(request: Request, call_next: Any) -> Any:
        host = request.client.host if request.client else None
        if host not in LOCAL:
            raise HTTPException(403, "observer API is local only")
        return await call_next(request)

    @app.get("/api/runs")
    async def runs() -> list[dict[str, Any]]:
        return store.runs()

    @app.get("/api/runs/{sim}/summary")
    async def summary(sim: str) -> dict[str, Any]:
        return {**monitor.summary(sim), "links": store.towns(sim)}

    @app.get("/api/runs/{sim}/towns/{town}")
    async def town_view(sim: str, town: str) -> dict[str, Any]:
        return monitor.town_view(sim, town)

    @app.get("/api/runs/{sim}/events")
    async def events(
        sim: str,
        town: str | None = None,
        types: str | None = None,
        agent: str | None = None,
        after_lamport: int = -1,
        limit: int = Query(300, ge=1, le=5000),
    ) -> list[dict[str, Any]]:
        wanted = [t for t in (types or "").split(",") if t]
        return store.events(
            sim, town=town, types=wanted, after_lamport=after_lamport, limit=limit, agent=agent
        )

    @app.get("/api/runs/{sim}/outputs/{kind}")
    async def outputs(
        sim: str, kind: str, after_id: int = 0, limit: int = Query(500, ge=1, le=5000)
    ) -> list[dict[str, Any]]:
        if kind not in KINDS:
            raise HTTPException(404, f"unknown output kind {kind}")
        return store.outputs(sim, kind, after_id=after_id, limit=limit)

    @app.get("/api/runs/{sim}/graph")
    async def graph(sim: str, window: int = 200) -> dict[str, Any]:
        hi = monitor.run(sim).society.max_tick
        return monitor.graph(sim, hi - window, hi)

    @app.websocket("/api/stream")
    async def stream(ws: WebSocket) -> None:
        host = ws.client.host if ws.client else None
        if host not in LOCAL:
            await ws.close(code=4403)
            return
        await ws.accept()
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=5000)
        subscribers.add(q)
        try:
            while True:
                await ws.send_json(await q.get())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            subscribers.discard(q)

    if dist is not None and (dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/")
        async def index() -> FileResponse:
            return FileResponse(dist / "index.html")

    return app
