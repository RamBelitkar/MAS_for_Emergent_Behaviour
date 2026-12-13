"""Local API of the town service (README_TOWN_RUNTIME §6, README_NETWORK_SECURITY §2).

FastAPI bound to 127.0.0.1 only. Every request needs the per-launch bearer token (``Authorization:
Bearer <token>``); the WebSocket also accepts it as ``?token=`` because browsers cannot set
headers on WebSockets. No endpoint changes world state: operator commands are start, pause,
resume and stop, each logged as ``run.*`` with actor ``operator``.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import time
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from mas.contracts.api import (
    AgentDetail,
    AgentSummary,
    ControlCommand,
    EventsPage,
    InteractionSeries,
    LocalMetrics,
    TownStatus,
    WorldView,
)
from mas.town import views
from mas.town.interactions import InteractionTracker
from mas.town.service import TownService

LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


def create_app(service: TownService) -> FastAPI:
    app = FastAPI(title="MAS town service", docs_url=None, redoc_url=None, openapi_url=None)
    rt = service.rt

    def _ok_token(given: str | None) -> bool:
        return given is not None and hmac.compare_digest(given.encode(), service.token.encode())

    async def auth(request: Request) -> None:
        if request.client is not None and request.client.host not in LOCAL_HOSTS:
            raise HTTPException(403, "local connections only")
        header = request.headers.get("authorization", "")
        if not header.startswith("Bearer ") or not _ok_token(header[7:]):
            raise HTTPException(401, "missing or wrong token")

    @app.exception_handler(HTTPException)
    async def _http(_: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

    def _since_tick() -> float | None:
        return round(time.monotonic() - rt.last_tick_at, 1) if rt.run_state == "running" else None

    def _status() -> TownStatus:
        observer = service.observer_view() if service.observer_view is not None else None
        return views.status(
            rt, seconds_since_tick=_since_tick(), max_ticks=service.max_ticks, observer=observer
        )

    @app.get("/status", dependencies=[Depends(auth)])
    async def get_status() -> TownStatus:
        return _status()

    @app.get("/health", dependencies=[Depends(auth)])
    async def get_health() -> dict[str, Any]:
        return {"ok": service.error is None, "state": rt.run_state, "error": service.error}

    @app.post("/control/{action}", dependencies=[Depends(auth)])
    async def control(action: str, request: Request) -> TownStatus:
        reason = None
        body = await request.body()
        try:
            extra = json.loads(body) if body else {}
            cmd = ControlCommand.model_validate({**extra, "action": action})
        except (ValueError, ValidationError):
            raise HTTPException(422, 'body must be {"reason": text}') from None
        reason = cmd.reason
        if action == "start":
            service.start(reason)
        elif action == "pause":
            service.pause(reason)
        elif action == "resume":
            service.resume(reason)
        elif action == "stop":
            await service.stop(reason or "operator stop")
        else:
            raise HTTPException(404, f"unknown command {action}")
        return _status()

    @app.get("/agents", dependencies=[Depends(auth)])
    async def get_agents() -> list[AgentSummary]:
        return views.agent_summaries(rt)

    @app.get("/agents/{agent_id}", dependencies=[Depends(auth)])
    async def get_agent(agent_id: str) -> AgentDetail:
        detail = views.agent_detail(rt, agent_id)
        if detail is None:
            raise HTTPException(404, "no such agent")
        return detail

    @app.get("/world", dependencies=[Depends(auth)])
    async def get_world() -> WorldView:
        return views.world_view(rt)

    @app.get("/events", dependencies=[Depends(auth)])
    async def get_events(
        after_seq: int = Query(0, ge=0),
        types: str | None = Query(None, description="comma-separated event types"),
        limit: int = Query(500, ge=1, le=5000),
    ) -> EventsPage:
        wanted = [t for t in (types or "").split(",") if t]
        events = rt.store.page(after_seq, wanted, limit)
        nxt = events[-1].town_sequence if events else after_seq
        return EventsPage(
            events=[e.model_dump(mode="json") for e in events],
            next_after_seq=nxt,
            last_seq=rt.store.last_sequence(),
        )

    @app.get("/metrics/local", dependencies=[Depends(auth)])
    async def get_metrics() -> LocalMetrics:
        return views.local_metrics(rt)

    interactions = InteractionTracker(rt)

    @app.get("/metrics/interactions", dependencies=[Depends(auth)])
    async def get_interactions() -> InteractionSeries:
        return interactions.series()

    @app.websocket("/stream")
    async def stream(ws: WebSocket) -> None:
        given = ws.query_params.get("token")
        header = ws.headers.get("authorization", "")
        if header.startswith("Bearer "):
            given = header[7:]
        host = ws.client.host if ws.client else None
        if not _ok_token(given) or (host is not None and host not in LOCAL_HOSTS):
            await ws.close(code=4401)
            return
        await ws.accept()
        q = service.subscribe()
        try:
            status = _status()
            await ws.send_json({"kind": "status", "tick": rt.tick, "data": status.model_dump(mode="json")})
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=1.0)
                except TimeoutError:
                    status = _status()
                    msg = {"kind": "status", "tick": rt.tick, "data": status.model_dump(mode="json")}
                await ws.send_json(msg)
                if msg["kind"] == "delta":  # follow each tick's delta with fresh status
                    status = _status()
                    await ws.send_json(
                        {"kind": "status", "tick": rt.tick, "data": status.model_dump(mode="json")}
                    )
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            service.unsubscribe(q)
            with contextlib.suppress(Exception):
                await ws.close()

    return app
