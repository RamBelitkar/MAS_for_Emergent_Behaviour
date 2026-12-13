# MAS for Emergent Behaviour

A distributed virtual society of autonomous LLM agents, built to **observe emergent group behaviour** — and to detect, predict and mitigate harmful patterns while they happen.

Final-year project accompanying the survey *Toward Real-Time Reliability in LLM-Based Multi-Agent Systems*.

## Vision

Several PCs each run a **town**: its own population of LLM agents, map, resources, economy and history. Agents perceive, form beliefs and goals, plan, act, talk, trade, remember and learn — without a human prompting each step. Towns are linked peer-to-peer. A separate **observer** PC receives a copy of every event and looks for group-level patterns: cooperation, division of labour, conventions, institutions, inequality, conformity, collusion, loss of diversity.

**The simulation creates conditions; agents make local decisions; group-level behaviour is observed rather than scripted.**

```text
 Town A (GPU PC) ◄──P2P──► Town B (GPU PC) ◄──P2P──► Town C (GPU PC)
        └──────────── event copies ─────┴──────────────────┘
                                        ▼
                                Observer PC (analysis + dashboards)
```

## Features (planned)

- Persistent agents with traits, needs, beliefs, goals, memory and relationships
- World Engine that validates every action — the LLM never writes state
- Economy with production, markets and barter/currency; agent-created institutions and governance
- Any mix of local models per agent (Ollama, vLLM, OpenAI-compatible), on GPU PCs
- Peer-to-peer towns with signed messages, exactly-once cross-town trades and fault tolerance
- Passive observer with emergence metrics, detectors (calibrated on planted patterns), prediction with lead time
- Controlled mitigation experiments, off by default
- Electron desktop app: town dashboard and global dashboard
- Reproducible experiments: manifests, seeds, model digests, Parquet datasets

## Status

| Part | Status |
|---|---|
| Design documents (`docs/`) | Complete (M0). `json` examples are contract examples checked from M1 |
| New system (`mas/`, `apps/desktop/`) | M1 done: contracts, config loader, tooling. M2 done: single town with mock agents — World Engine (`mas/world`), SQLite event log (`mas/storage`), headless town runtime with crash recovery and replay check (`mas/town`, `python -m mas.town`). M3 implemented: LLM agents (`mas/agents`) with model router for Ollama / OpenAI-compatible servers (`mas/models`), structured output, memory, reflection, subagent mode, GPU queue and telemetry; verified with the in-process mock model. The live gate on a GPU PC (`pytest -m llm`) has not been run yet. M4 implemented: institutions, governance (proposals, votes, offices, rules with fees/taxes/limits/rewards), objective relationship record, power concentration metrics in `--report`; agents use them under neutral names (`group.*`, `proposal.*`). M5 implemented: local town API (FastAPI + WebSocket) and the Electron town dashboard (`apps/desktop`: map, agents, timeline, economy, relationships, institutions, messages, system); closing the window leaves the town running. M6 implemented: signed peer-to-peer links between towns (static peers or mDNS, optional mutual TLS), cross-town messages, news, two-phase trades and migration, durable outbox with exactly-once processing, fault injection; three towns verified as three processes on one machine (`python -m mas.dev up --towns 3`). Still to do for M6: the run on three LAN PCs. M7 in progress: the town app opens on a **pixel-art town view** (agents walking between buildings, activity feed, agent cards, minimap). The **observer station** lives in `prototype/`: towns push signed event batches to it, and it computes metrics, pattern candidates, early warnings and attributions while staying passive. Its dashboard has society, patterns, predictions, pixel town views and system tabs. The detectors catch their planted patterns in 20/20 seeds with no false alarms on the control. M7 leftovers done in M8: Parquet export, checkpoint-hash cross-check, conformity and polarisation detectors (detector v3). Still to do for M7: observer mode inside the desktop app (the observer has its own dashboard in `prototype/`). M8 implemented: experiment manifests, review script and batch runner (`python -m mas.experiments`), dataset export with dataset card and verify (`python -m mas.datasets`), statistics report from exported data alone, trained prediction model, and a mitigation engine that is off by default (double opt-in, signed interventions applied by the town). The pilot `dev-smoke` (isolated vs connected, 3 repeats, mock agents) ran end to end: [report](docs/experiments/dev-smoke-pilot-report.md). The runner drives towns on one machine; multi-PC experiments wait for the LAN setup. Lab PCs: `python -m mas.lab` sets up the three town PCs and the observer PC from their addresses (one bundle per PC, `doctor` checks, supervised `start`); towns are offline-first (a town keeps running without the network, queues what it has to send, starts together with the others through a start gate and catches up after a crash), and each town PC's screen shows a connection strip ([README_TOWN_DASHBOARD](docs/06-desktop/README_TOWN_DASHBOARD.md) §2.1). Tested with three towns and the observer on one PC; the run on three LAN PCs is still to do. |
| [prototype/](prototype/) | Observer station (M7): `observer/`, `frontend/`, `electron/`, see [prototype/README.md](prototype/README.md). The first single-world prototype is kept unchanged in [prototype/legacy/](prototype/legacy/). |

Note: [prototype/legacy/MAPPING_TO_ARCHITECTURE.md](prototype/legacy/MAPPING_TO_ARCHITECTURE.md) refers to the two original design documents by their old root paths; they now live in `docs/01-project/` and `docs/02-agents/`.

## Documentation

### 1. Project
| Document | Contents |
|---|---|
| [README_ARCHITECTURE](docs/01-project/README_ARCHITECTURE.md) | Components, processes, ownership, data flow per tick |
| [README_ARCHITECTURE_ELECTRON](docs/01-project/README_ARCHITECTURE_ELECTRON.md) | Original architecture design (topology, principles, phases) |
| [README_RESEARCH_OBJECTIVES](docs/01-project/README_RESEARCH_OBJECTIVES.md) | Research questions, hypotheses, variables, evidence criteria |
| [README_SYSTEM_REQUIREMENTS](docs/01-project/README_SYSTEM_REQUIREMENTS.md) | Hardware, software, network and LLM requirements |
| [README_DEVELOPMENT_GUIDE](docs/01-project/README_DEVELOPMENT_GUIDE.md) | Workflow, conventions, research-safety rules |
| [README_GLOSSARY](docs/01-project/README_GLOSSARY.md) | Shared definitions and ID formats |

### 2. Agents
| Document | Contents |
|---|---|
| [README_AGENT_ROLES_AND_WORKING](docs/02-agents/README_AGENT_ROLES_AND_WORKING.md) | Original agent design: identity, roles, state, life cycle |
| [README_AGENT_RUNTIME](docs/02-agents/README_AGENT_RUNTIME.md) | Scheduling, concurrency, failures, mock agents |
| [README_AGENT_LIFECYCLE](docs/02-agents/README_AGENT_LIFECYCLE.md) | Perception → beliefs → goals → plan → action → learning |
| [README_AGENT_PERSONALITY](docs/02-agents/README_AGENT_PERSONALITY.md) | Traits, motivation, risk tolerance, diversity |
| [README_AGENT_MEMORY](docs/02-agents/README_AGENT_MEMORY.md) | Working, episodic, semantic, social memory; retrieval; reflection |
| [README_AGENT_COMMUNICATION](docs/02-agents/README_AGENT_COMMUNICATION.md) | Channels, delivery, limits |
| [README_AGENT_MODEL_ROUTING](docs/02-agents/README_AGENT_MODEL_ROUTING.md) | Model profiles, providers, assignment, GPU queue |
| [README_OPEN_MODELS](docs/02-agents/README_OPEN_MODELS.md) | Open-weight model catalogue (Qwen3, Gemma 3, DeepSeek-R1, Phi-4, Mistral), GPU fit, setup script |
| [README_AGENT_SUBAGENTS](docs/02-agents/README_AGENT_SUBAGENTS.md) | Internal specialist calls of one agent |

### 3. Town and world
| Document | Contents |
|---|---|
| [README_TOWN_RUNTIME](docs/03-world/README_TOWN_RUNTIME.md) | Tick loop, run states, checkpoints, local API |
| [README_WORLD_ENGINE](docs/03-world/README_WORLD_ENGINE.md) | Validation pipeline, action catalogue, rules, invariants |
| [README_WORLD_SIMULATION](docs/03-world/README_WORLD_SIMULATION.md) | Map, time, weather, resources, needs, population |
| [README_ECONOMY](docs/03-world/README_ECONOMY.md) | Resources, recipes, trade, markets, currency |
| [README_POWER_AND_INFLUENCE](docs/03-world/README_POWER_AND_INFLUENCE.md) | Economic, political, social, informational power |
| [README_RELATIONSHIPS](docs/03-world/README_RELATIONSHIPS.md) | Objective records, subjective trust, networks |
| [README_INSTITUTIONS](docs/03-world/README_INSTITUTIONS.md) | Agent-created organisations |
| [README_GOVERNANCE](docs/03-world/README_GOVERNANCE.md) | Proposals, voting, offices, rules |

### 4. Distributed system and networking
| Document | Contents |
|---|---|
| [README_DISTRIBUTED_ARCHITECTURE](docs/04-network/README_DISTRIBUTED_ARCHITECTURE.md) | Multi-PC execution, time modes, run control |
| [README_PEER_TO_PEER_NETWORK](docs/04-network/README_PEER_TO_PEER_NETWORK.md) | Transport, envelopes, delivery semantics |
| [README_EVENT_PROTOCOL](docs/04-network/README_EVENT_PROTOCOL.md) | Event envelope, ordering, full catalogue |
| [README_STATE_SYNCHRONIZATION](docs/04-network/README_STATE_SYNCHRONIZATION.md) | Shared views, cross-town trade, migration |
| [README_NETWORK_SECURITY](docs/04-network/README_NETWORK_SECURITY.md) | Keys, signatures, trust boundaries |
| [README_FAULT_TOLERANCE](docs/04-network/README_FAULT_TOLERANCE.md) | Failures, outboxes, idempotency, recovery |

### 5. Emergence monitoring and research
| Document | Contents |
|---|---|
| [README_OBSERVER_SYSTEM](docs/05-research/README_OBSERVER_SYSTEM.md) | Ingestion, passivity, global ordering |
| [README_EMERGENCE_ENGINE](docs/05-research/README_EMERGENCE_ENGINE.md) | Detectors, null models, calibration |
| [README_EMERGENCE_METRICS](docs/05-research/README_EMERGENCE_METRICS.md) | Metric definitions and formulas |
| [README_BEHAVIOUR_ANALYSIS](docs/05-research/README_BEHAVIOUR_ANALYSIS.md) | Individual and collective analysis |
| [README_PREDICTION_ENGINE](docs/05-research/README_PREDICTION_ENGINE.md) | Forecasting with lead time |
| [README_MITIGATION_ENGINE](docs/05-research/README_MITIGATION_ENGINE.md) | Controlled interventions |
| [README_EXPERIMENT_PROTOCOL](docs/05-research/README_EXPERIMENT_PROTOCOL.md) | Design, review, statistics, experiment order |
| [README_DATA_COLLECTION](docs/05-research/README_DATA_COLLECTION.md) | What is logged, exports, dataset card |

### 6. Desktop application
| Document | Contents |
|---|---|
| [README_ELECTRON_APP](docs/06-desktop/README_ELECTRON_APP.md) | Main/preload/renderer, security, service supervision |
| [README_TOWN_DASHBOARD](docs/06-desktop/README_TOWN_DASHBOARD.md) | One town's screen |
| [README_GLOBAL_DASHBOARD](docs/06-desktop/README_GLOBAL_DASHBOARD.md) | Observer screens |
| [README_VISUALIZATION](docs/06-desktop/README_VISUALIZATION.md) | Chart and graph catalogue |
| [README_DESIGN_SYSTEM](docs/06-desktop/README_DESIGN_SYSTEM.md) | Tokens, components, layouts |

### 7. Testing, deployment and maintenance
| Document | Contents |
|---|---|
| [README_TESTING](docs/07-operations/README_TESTING.md) | Test levels, research-specific tests |
| [README_REPRODUCIBILITY](docs/07-operations/README_REPRODUCIBILITY.md) | Manifests, seeds, reruns |
| [README_INSTALLATION](docs/07-operations/README_INSTALLATION.md) | **Step-by-step lab setup with the installer** (one .exe per PC + a setup file) |
| [README_DEPLOYMENT](docs/07-operations/README_DEPLOYMENT.md) | Installing and running across PCs |
| [README_CONFIGURATION](docs/07-operations/README_CONFIGURATION.md) | Config files, precedence, validation |
| [README_DATABASE](docs/07-operations/README_DATABASE.md) | SQLite schemas, event log, migrations |
| [README_LOGGING_AND_DEBUGGING](docs/07-operations/README_LOGGING_AND_DEBUGGING.md) | Logs, diagnostics, troubleshooting |
| [README_BACKUP_AND_RECOVERY](docs/07-operations/README_BACKUP_AND_RECOVERY.md) | Snapshots, restore, replay, forks |

## Roadmap

The environment must be complete and verified before real research runs begin.

| Milestone | Builds | Done when |
|---|---|---|
| **M0** Docs | this documentation set | reviewed and agreed |
| **M1** Contracts & tooling | pydantic contracts, config loader, tooling | every JSON example in docs validates |
| **M2** Single town, no LLM | World Engine, simulation, economy, storage, town runtime, mock agents | 1000 ticks, invariants hold, same seed ⇒ same log, crash-resume works |
| **M3** LLM agents | model router, lifecycle, memory, personality, communication, subagents | 10 LLM agents run 200 ticks unattended; GPU throughput measured |
| **M4** Social systems | relationships, power, institutions, governance | every action path exercised by mock scenarios |
| **M5** Town desktop | Electron town mode | UI live; closing window keeps town running |
| **M6** Multiple towns | P2P, sync, security, fault tolerance | 3 towns on LAN; exactly-once trades under faults |
| **M7** Observer | ingestion, metrics, emergence engine, global dashboard | detectors pass calibration on planted patterns; passivity verified |
| **M8** Experiment harness | manifests, runner, export, prediction, mitigation | pilot experiment end-to-end to a report |

**Environment-ready gate:** M1–M8 acceptance checks pass and both a mock run and a short LLM run reproduce from their manifests. Then experiments E0–E6 ([README_EXPERIMENT_PROTOCOL](docs/05-research/README_EXPERIMENT_PROTOCOL.md) §7) begin.

## Quick start

```bash
python3.11 -m venv .venv && .venv/bin/pip install -e ".[dev]"
scripts/check.sh                                                   # lint, types, tests
# one town, rule-based mock agents (no GPU)
.venv/bin/python -m mas.town --config configs/towns/town-a.yaml --tick-ms 0 --max-ticks 500
# one town, ten LLM agents on a local model (open-weight models via Ollama, see README_OPEN_MODELS)
.venv/bin/python -m mas.models list                               # catalogue + what fits your GPU
.venv/bin/python -m mas.models pull qwen3-4b embed-nomic
.venv/bin/python -m mas.models check qwen3-4b embed-nomic
.venv/bin/python -m mas.town --config configs/towns/town-a-llm.yaml --max-ticks 200
.venv/bin/python -m mas.town --config configs/towns/town-a-llm.yaml --report
# observer station + three towns pushing to it (keys: python -m mas.keys new --id observer / town-a …)
(cd prototype && ../.venv/bin/python -m observer)                  # dashboard: http://127.0.0.1:8302
.venv/bin/python -m mas.town --config configs/towns/town-a.yaml --observer ws://127.0.0.1:8301 \
    --observer-key ed25519:file:keys/observer.pub
```
More commands in [README_DEVELOPMENT_GUIDE](docs/01-project/README_DEVELOPMENT_GUIDE.md). The observer station is described in [prototype/README.md](prototype/README.md), the first prototype in [prototype/legacy/README.md](prototype/legacy/README.md).
