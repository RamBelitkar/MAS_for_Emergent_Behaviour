"""FastAPI backend for the monitoring UI.

Run:  python -m uvicorn backend.server:app --port 8000   (from the testbed folder)
The UI connects to ws://localhost:8000/ws for live events.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import GameSettings, default_agents, lab_agents
from .runner import EventLog, Game

app = FastAPI(title="LLM-MAS reliability testbed")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

log = EventLog()
state: dict = {"game": None, "loop": None}
clients: set[WebSocket] = set()
queue: asyncio.Queue | None = None


@app.on_event("startup")
async def startup():
    global queue
    queue = asyncio.Queue()
    state["loop"] = asyncio.get_running_loop()
    asyncio.create_task(broadcaster())


async def broadcaster():
    while True:
        ev = await queue.get()
        dead = []
        for ws in list(clients):
            try:
                await ws.send_json(ev)
            except Exception:
                dead.append(ws)
        for ws in dead:
            clients.discard(ws)


def listener(ev: dict):
    # called from the game thread
    loop = state["loop"]
    if loop and queue is not None:
        loop.call_soon_threadsafe(queue.put_nowait, ev)


@app.get("/api/settings/default")
def default_settings():
    s = GameSettings(agents=default_agents())
    return {"mock": s.to_dict(), "lab_example": GameSettings(agents=lab_agents()).to_dict()}


@app.post("/api/game/start")
def start(body: dict):
    g: Game | None = state["game"]
    if g and g.running:
        g.world.stopped.set()
        g.thread.join(timeout=10)
    settings = GameSettings.from_dict(body.get("settings", body))
    g = Game(settings, log, listener, label=body.get("label", ""))
    state["game"] = g
    g.start()
    return {"ok": True, "game_id": g.id}


@app.post("/api/game/{cmd}")
def control(cmd: str):
    g: Game | None = state["game"]
    if not g:
        return {"ok": False, "error": "no game"}
    if cmd == "pause":
        g.world.paused.set()
    elif cmd == "resume":
        g.world.paused.clear()
    elif cmd == "stop":
        g.world.stopped.set()
    else:
        return {"ok": False, "error": f"unknown command {cmd}"}
    listener({"type": "control", "source": "ui", "command": cmd, "game_id": g.id, "round": g.world.round})
    return {"ok": True}


@app.get("/api/game")
def current():
    g: Game | None = state["game"]
    if not g:
        return {"game": None}
    return {"game": g.id, "running": g.running, "paused": g.world.paused.is_set(), "events": g.events}


@app.post("/api/hosts/check")
async def check_hosts(body: dict):
    """Ping each Ollama host (PC health). body = {"hosts": ["http://ip:11434", ...]}"""
    out = {}
    async with httpx.AsyncClient(timeout=3) as c:
        for h in body.get("hosts", []):
            if h == "mock":
                out[h] = {"ok": True, "models": ["mock"]}
                continue
            try:
                r = await c.get(f"{h}/api/tags")
                out[h] = {"ok": r.status_code == 200, "models": [m["name"] for m in r.json().get("models", [])]}
            except Exception as e:
                out[h] = {"ok": False, "error": type(e).__name__}
    return out


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    g: Game | None = state["game"]
    if g:  # let a reconnecting UI catch up
        await ws.send_json({"type": "replay", "source": "server", "events": list(g.events)})
    clients.add(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        clients.discard(ws)


DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/")
    def index():
        return FileResponse(DIST / "index.html")
