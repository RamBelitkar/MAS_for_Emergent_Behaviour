# System Architecture

**Status:** Design

## 1. Purpose and scope

How the system is split into components and processes, which component owns which data, and how they talk to each other. This document is the map; each component has its own document with the details.

The original architecture is in [README_ARCHITECTURE_ELECTRON](README_ARCHITECTURE_ELECTRON.md). This document keeps its principles and topology and records one change: **the simulation core is written in Python**, and Electron/React is used only for the desktop interface. Everywhere the original document says "Node.js services", read "Python services".

## 2. Topology

```text
   PC 1 (GPU)                 PC 2 (GPU)                 PC 3 (GPU)
 ┌───────────────────┐      ┌───────────────────┐      ┌───────────────────┐
 │ Electron (town)   │      │ Electron (town)   │      │ Electron (town)   │
 │   │ HTTP+WS        │      │   │               │      │   │               │
 │ ┌─▼──────────────┐│      │ ┌─▼─────────────┐ │      │ ┌─▼─────────────┐ │
 │ │ Town Runtime   ││      │ │ Town Runtime  │ │      │ │ Town Runtime  │ │
 │ │  World Engine  ││      │ │  …            │ │      │ │  …            │ │
 │ │  Agent Runtime ││      │ │               │ │      │ │               │ │
 │ │  Model Router ─┼┼─► Ollama / vLLM (local GPU)     │ │               │ │
 │ │  SQLite        ││      │ │               │ │      │ │               │ │
 │ │  Net Node ◄────┼┼──────┼─┼──► Net Node ◄─┼─┼──────┼─┼──► Net Node   │ │
 │ └──────┬─────────┘│      │ └──────┬────────┘ │      │ └──────┬────────┘ │
 └────────┼──────────┘      └────────┼──────────┘      └────────┼──────────┘
          │  one-way event stream    │                          │
          └──────────────────────────┼──────────────────────────┘
                                     ▼
                         PC 4 — OBSERVER
                 ┌──────────────────────────────┐
                 │ Electron (observer mode)     │
                 │ Observer service (Python)    │
                 │  Ingestion → Event store     │
                 │  Metrics → Emergence engine  │
                 │  Behaviour / Prediction      │
                 │  Mitigation (off by default) │
                 └──────────────────────────────┘
```

## 3. Processes

| Process | Runs on | Language | Starts with |
|---|---|---|---|
| Town service (`python -m mas.town`) | each town PC | Python 3.11+, asyncio | Electron, or headless from the command line |
| Model server (Ollama or vLLM) | each town PC (or a shared GPU box) | external | system service |
| Observer service (`python -m mas.observer`) | observer PC | Python | Electron, or headless |
| Desktop app (`apps/desktop`) | every PC | Electron + React | user |
| Experiment runner (`python -m mas.experiments`) | observer PC | Python | operator |

The town service runs on its own. Electron only starts it, shows it, and sends operator commands. Closing the window does not stop the town (see [README_TOWN_RUNTIME](../03-world/README_TOWN_RUNTIME.md)).

## 4. Components inside a town service

```text
             operator commands (HTTP)         live view (WebSocket)
                       │                              ▲
                ┌──────▼──────────────────────────────┴───────┐
                │ Local API (FastAPI, 127.0.0.1 only)          │
                └──────┬──────────────────────────────▲───────┘
                       │                              │
   ┌───────────────────▼──────────────────────────────┴─────────────┐
   │ Town Runtime: clock, scheduler, lifecycle, checkpoints          │
   │                                                                 │
   │  ┌──────────────┐  proposals   ┌──────────────┐   events        │
   │  │ Agent Runtime├─────────────►│ World Engine ├──────────┐      │
   │  │  lifecycle   │◄─────────────┤  rules       │          │      │
   │  │  memory      │  outcomes    │  economy     │          ▼      │
   │  │  personality │              │  relations   │     ┌─────────┐ │
   │  │  comms       │              │  institutions│     │EventBus │ │
   │  └──────┬───────┘              │  governance  │     └──┬──┬──┬┘ │
   │         │ prompts              └──────┬───────┘        │  │  │  │
   │  ┌──────▼───────┐                     │ state          │  │  │  │
   │  │ Model Router │               ┌─────▼────────┐       │  │  │  │
   │  └──────┬───────┘               │ Storage      │◄──────┘  │  │  │
   │         │                       │ (SQLite)     │          │  │  │
   └─────────┼───────────────────────┴──────────────┴──────────┼──┼──┘
             ▼                                                 │  │
       Ollama / vLLM                                  Net Node ◄┘  └► Observer stream
```

| Component | Owns | Document |
|---|---|---|
| Town Runtime | clock, schedule, run state, checkpoints | [README_TOWN_RUNTIME](../03-world/README_TOWN_RUNTIME.md) |
| World Engine | all objective world state; action validation | [README_WORLD_ENGINE](../03-world/README_WORLD_ENGINE.md) |
| World simulation | map, environment, resources, population processes | [README_WORLD_SIMULATION](../03-world/README_WORLD_SIMULATION.md) |
| Economy | inventories, recipes, markets, trades | [README_ECONOMY](../03-world/README_ECONOMY.md) |
| Relationships | objective interaction history between agents | [README_RELATIONSHIPS](../03-world/README_RELATIONSHIPS.md) |
| Institutions / governance | organisations, rules, offices, votes | [README_INSTITUTIONS](../03-world/README_INSTITUTIONS.md), [README_GOVERNANCE](../03-world/README_GOVERNANCE.md) |
| Agent Runtime | agents' subjective state: beliefs, goals, memories, assessments | [README_AGENT_RUNTIME](../02-agents/README_AGENT_RUNTIME.md) |
| Model Router | model profiles, provider adapters, GPU queue | [README_AGENT_MODEL_ROUTING](../02-agents/README_AGENT_MODEL_ROUTING.md) |
| EventBus + Storage | event log, current-state tables | [README_EVENT_PROTOCOL](../04-network/README_EVENT_PROTOCOL.md), [README_DATABASE](../07-operations/README_DATABASE.md) |
| Net Node | peers, envelopes, outbox, cross-town protocols | [README_PEER_TO_PEER_NETWORK](../04-network/README_PEER_TO_PEER_NETWORK.md) |
| Observer stream | one-way copy of events to the observer | [README_OBSERVER_SYSTEM](../05-research/README_OBSERVER_SYSTEM.md) |

## 5. Ownership rules

1. **Objective state** (where an agent is, what it holds, which rules are in force) is written only by the World Engine.
2. **Subjective state** (what an agent believes, wants, remembers, thinks of others) is written only by the Agent Runtime, from validated model output.
3. **Every write produces an event in the same database transaction.** No state change without an event; no event without its state change.
4. **A town is authoritative for its own state.** Other towns send requests; they never write.
5. **The observer only reads.** In baseline conditions no data flows from the observer to towns. The mitigation engine is the only exception and is enabled per condition.
6. **Electron holds no simulation state.** It renders what the local API sends.

## 6. Data flow in one tick

```text
1. Clock advances tick t.
2. World simulation runs deterministic processes: regeneration, needs decay, travel progress,
   random events (seeded), message delivery, expiring proposals.        → events
3. Scheduler picks agents due for a decision (timer, trigger event, urgency).
4. For each picked agent (concurrently, limited by the GPU queue):
     a. build observation packet + retrieve memories
     b. call model through router → structured response
     c. validate response; apply subjective updates                    → events
     d. submit action proposal to World Engine
5. World Engine resolves proposals of tick t in a seeded random order:
     validate → apply atomically → outcome                             → events
6. Outcomes are queued as observations for the next decision of each agent.
7. Net node sends queued cross-town messages; receives and hands incoming ones to the engine.
8. Every N ticks: checkpoint.  Every round: heartbeat to peers.
```

Model calls are slow (seconds). Step 4 runs asynchronously: agents whose calls are still running at the end of the tick submit their proposals in a later tick. The proposal records both the tick the decision started and the tick it was applied, so analysis can account for this delay.

## 7. Communication between processes

| From → To | Transport | Format |
|---|---|---|
| Electron renderer → preload → main | Electron IPC (validated channels) | JSON |
| Electron main → town/observer service | HTTP on `127.0.0.1` + WebSocket | JSON (pydantic schemas exported as JSON Schema) |
| Town → model server | HTTP (Ollama API or OpenAI-compatible) | JSON |
| Town ↔ town | WebSocket over TLS on the LAN | signed envelopes |
| Town → observer | WebSocket over TLS, push only | signed event batches |

## 8. Code layout

```text
mas/                Python package
  contracts/        pydantic models: ids, events, actions, configs, API messages
  world/            engine, simulation, economy, relationships, institutions, governance
  agents/           runtime, lifecycle, memory, personality, communication, subagents, mock agents
  models/           router, adapters (ollama, openai_compat, mock)
  town/             runtime, scheduler, event bus, checkpoints, local API
  net/              node, envelope, signing, outbox, sync, fault injection
  observer/         ingestion, store, metrics, emergence, behaviour, prediction, mitigation, API
  experiments/      manifest, runner, export
  storage/          repositories, migrations
apps/desktop/       Electron main + preload, React renderer (town mode, observer mode)
configs/            towns/, agents/, model_profiles/, experiments/
tests/              unit/, integration/, scenarios/
prototype/          first version, kept as is for reference
```

## 9. Technology choices

| Concern | Choice | Reason |
|---|---|---|
| Core language | Python 3.11+ asyncio | Same language as the analysis; good LLM and graph libraries |
| Schemas | pydantic v2 | Validation of model output, events, configs; exports JSON Schema for the UI |
| Local API | FastAPI + uvicorn, WebSocket | Already used in the prototype |
| Storage | SQLite (WAL mode) via SQLAlchemy Core, Alembic migrations | One file per town, no server, easy backup |
| Model serving | Ollama (default), vLLM (higher throughput), any OpenAI-compatible endpoint | GPU PCs; provider-neutral |
| Networking | `websockets` + TLS, `zeroconf` for discovery, PyNaCl (Ed25519) for signatures | Simple, testable on one machine |
| Graphs / metrics | networkx, numpy, pandas, scipy | |
| Analysis export | Parquet (pyarrow) + CSV | |
| Desktop | Electron + React + Vite; charts with a React chart library; graph view with a force-directed graph component | |

## 10. Acceptance criteria

- Each process can be started and stopped on its own.
- A town runs headless with no Electron.
- No module except `mas/world` writes objective state (checked by a test that scans repository writes).
- Three towns and an observer run on one machine with different ports (for development and tests).

## 11. Open questions

- vLLM vs Ollama as the default on GPU PCs: decide after measuring throughput with 10–20 agents on the lab hardware (see [README_SYSTEM_REQUIREMENTS](README_SYSTEM_REQUIREMENTS.md)).
- Whether one shared GPU server for all towns is allowed in some experiments (it would remove "one model per PC" as a confound but changes latency).
