# Distributed Multi-Agent Society --- Architecture README

## 1. Project vision

Build a persistent, distributed virtual society populated by autonomous
LLM-based agents. Multiple computers run separate towns. Each town owns
its local population, world state, resources, history and simulation
runtime. Towns communicate and influence one another over a peer-to-peer
network.

A separate monitoring computer observes the society, reconstructs
interactions and analyzes possible emergent behaviour. It should
initially operate in **read-only mode** so observation does not
influence the behaviour being studied.

The system is a research environment, not a scripted animation. Agents
must make decisions from their own state, observations, goals, memories
and interactions. The simulation must not prescribe the group-level
outcome.

## 2. High-level topology

``` text
                 DISTRIBUTED VIRTUAL SOCIETY

  PC 1                         PC 2                         PC 3
  Town A                       Town B                       Town C
  ┌────────────────────┐       ┌────────────────────┐       ┌────────────────────┐
  │ Electron UI        │       │ Electron UI        │       │ Electron UI        │
  │ Town Renderer      │       │ Town Renderer      │       │ Town Renderer      │
  ├────────────────────┤       ├────────────────────┤       ├────────────────────┤
  │ Town Runtime       │       │ Town Runtime       │       │ Town Runtime       │
  │ World Engine       │       │ World Engine       │       │ World Engine       │
  │ Agent Runtime(s)   │       │ Agent Runtime(s)   │       │ Agent Runtime(s)   │
  │ LLM Model Adapter  │       │ LLM Model Adapter  │       │ LLM Model Adapter  │
  │ Local Memory/DB    │       │ Local Memory/DB    │       │ Local Memory/DB    │
  │ P2P Network Node   │◄─────►│ P2P Network Node   │◄─────►│ P2P Network Node   │
  └─────────┬──────────┘       └─────────┬──────────┘       └─────────┬──────────┘
            └───────────────────────────┼────────────────────────────┘
                                        │ Event copies / telemetry
                                        ▼
                           PC 4 — OBSERVATION STATION
                           ┌────────────────────────────┐
                           │ Electron Monitoring UI     │
                           │ Global Society Dashboard   │
                           ├────────────────────────────┤
                           │ Observation Service        │
                           │ Event Store / Graph Builder│
                           │ Emergence Analysis Engine  │
                           │ Timeline / Alert Service   │
                           └────────────────────────────┘
```

Each town is an autonomous simulation process, not merely a scene
rendered on screen. A town should continue evolving even when its
renderer is minimized or closed, subject to the runtime's configured
pause and shutdown behaviour.

## 3. Main architectural components

### 3.1 Electron desktop application

Use Electron.js as the desktop application shell. Electron is
responsible for the desktop window, renderer, operating-system
integration and packaging. It should not contain the core simulation
rules.

Recommended separation:

-   **Electron Main Process:** creates windows, manages application
    lifecycle and starts/stops local services.
-   **Preload Layer:** exposes a narrow, validated API from the main
    process to the renderer.
-   **Renderer:** React-based town view or monitoring dashboard.
-   **Local Runtime Services:** Node.js services for simulation
    orchestration, model adapters, networking and persistence.

Keep `nodeIntegration` disabled in the renderer. Use `contextIsolation`,
a preload bridge and explicit IPC channels. Validate IPC payloads and
never expose unrestricted filesystem, shell or network access to the
renderer.

### 3.2 Town Runtime

One Town Runtime runs on each town PC. It owns:

-   Town identity and configuration.
-   Local simulation clock and tick scheduling.
-   Population and agent lifecycle.
-   Local world state and rules.
-   Resources, production, inventory and exchange.
-   Local events and environmental changes.
-   Town-level persistence and recovery.
-   Network identity and cross-town messages.

The Town Runtime coordinates services but must not dictate the agents'
social decisions.

### 3.3 World Engine

The World Engine is the authoritative validator for changes to a town's
world state.

It receives proposed actions from agents and checks:

-   Does the agent exist and have permission to perform this action?
-   Are required resources available?
-   Is the target reachable or addressable?
-   Does the action violate a world rule?
-   Can the action be applied atomically?
-   What state changes and events result?

The LLM never directly edits the database or world state. It submits a
structured action proposal; the World Engine accepts, rejects or
partially applies it and returns the result.

### 3.4 Agent Runtime

The Agent Runtime manages individual agents:

-   Loads agent identity, role, configuration and persistent state.
-   Builds the context for an agent's decision cycle.
-   Selects the configured model adapter.
-   Requests a structured decision from the LLM.
-   Validates the response schema.
-   Submits proposed actions to the World Engine.
-   Stores approved memories and state changes.
-   Schedules the next decision cycle.

An agent is an autonomous entity with persistent state, not a one-time
prompt or a scripted NPC.

### 3.5 LLM Model Adapter

Keep model access behind a provider-neutral interface. A town or
individual agent can be configured to use a different model, depending
on the final hardware and deployment plan.

The adapter should support:

-   Model/provider identity and version.
-   Local or remote inference endpoint.
-   Request timeout and retry policy.
-   Token/context limits.
-   Structured output or JSON response mode where available.
-   Concurrency limits and request queueing.
-   Usage and latency telemetry.

Do not hard-code one model provider into the simulation logic. Model
diversity should be configurable. If different agents use different
models, assign the model at the agent configuration level. If a town
uses one model for several agents, retain separate agent identities,
prompts, memories and state.

### 3.6 Local persistence

Each town owns its own durable data. SQLite is a suitable starting point
for a local prototype; the storage interface should allow a later
database change.

Persist at minimum:

-   Town configuration and world state.
-   Agent identity and current state.
-   Needs, goals, beliefs and relationships.
-   Long-term memories and important experiences.
-   Inventory, resources and transactions.
-   Messages and social interactions.
-   Event log and simulation checkpoints.
-   Model and prompt configuration used for each run.

Use an append-only event log alongside current-state tables. This makes
it possible to reconstruct what happened and analyze temporal patterns.

### 3.7 Peer-to-peer network

Towns exchange messages and world-level events without routing all agent
decisions through a central LLM.

A practical staged implementation:

1.  Begin with a simple network transport and a small number of known
    peers on the same LAN.
2.  Define message envelopes, authentication, acknowledgements and retry
    behaviour.
3.  Add peer discovery/signalling.
4.  Move suitable traffic to peer-to-peer channels, such as WebRTC
    DataChannels, if required.
5.  Add reconnection, duplicate detection and offline buffering.

WebRTC generally needs a signalling mechanism to establish connections;
peer-to-peer does not mean that discovery and connection setup happen
automatically.

The network carries messages and agreed cross-town transactions. Each
town remains authoritative for its own local state. For example, Town A
cannot directly edit Town B's inventory; it sends a trade proposal and
Town B decides whether to accept it.

### 3.8 Observation and Emergence Engine

The monitoring PC receives event copies from towns. Its responsibilities
are separate from the simulation:

**Observation Service** - Receives and validates event envelopes. -
Tracks town and agent identities. - Orders events using simulation
sequence information and timestamps. - Handles duplicate events and
temporary disconnections. - Builds interaction histories and graph
edges.

**Emergence Analysis Engine** - Detects changes in group-level behaviour
over time. - Looks for cooperation, division of labour, convention
formation, opinion convergence, conformity, collusion, error propagation
and loss of diversity. - Compares local-town patterns with society-wide
patterns. - Reports evidence, confidence and uncertainty rather than
treating every correlation as proof of emergence.

**Monitoring UI** - Shows town status and connectivity. - Shows
population, resources and major events. - Displays agent interaction
networks. - Provides a timeline, filters and event inspection. -
Displays candidate emergence patterns and supporting evidence.

The monitoring system should initially be passive. Do not feed alerts or
analysis back into agents during baseline experiments. Intervention can
be introduced later as a separately controlled experimental condition.

## 4. Suggested technology boundaries

These are implementation candidates, not mandatory choices:

  -----------------------------------------------------------------------
  Layer                               Candidate
  ----------------------------------- -----------------------------------
  Desktop shell                       Electron.js

  Renderer                            React

  Local orchestration                 Node.js

  LLM inference                       Provider/model adapters; local or
                                      remote runtimes

  Local persistence                   SQLite initially

  P2P transport                       WebRTC DataChannels with
                                      signalling, or a simpler LAN
                                      transport for the first prototype

  Event validation                    JSON Schema or an equivalent
                                      runtime validator

  Graph analysis                      Graphology or a Python
                                      graph-analysis service

  Analysis                            Python services where useful

  Visualization                       React charts/graph views; Three.js
                                      only if 3D adds research value
  -----------------------------------------------------------------------

Do not start with 3D graphics. First prove that towns, agents, actions,
memory and network communication work correctly. Add richer
visualization after the simulation core is stable.

## 5. Event contract

Every meaningful state transition or interaction should create a
structured event. Example:

``` json
{
  "event_id": "evt-unique-id",
  "simulation_id": "society-run-001",
  "sequence": 1842,
  "simulation_tick": 91,
  "occurred_at": "2026-12-09T10:30:00Z",
  "source_town_id": "town-a",
  "source_agent_id": "agent-a-014",
  "target_town_id": "town-b",
  "target_agent_id": "agent-b-003",
  "event_type": "trade.proposal_sent",
  "payload": {
    "offered_resource": "grain",
    "offered_quantity": 5,
    "requested_resource": "tools",
    "requested_quantity": 2
  },
  "schema_version": 1
}
```

Use globally unique IDs. Sequence numbers should be scoped and
documented (for example, per town). Timestamps alone are not enough to
establish a reliable total order across computers. Preserve causal
references such as message IDs, proposal IDs and transaction IDs.

Record prompts/configuration, decisions, messages, action proposals,
validation outcomes and state transitions where needed for the
experiment. Do **not** collect or expose private model chain-of-thought.
Store concise decision summaries and observable evidence instead.

## 6. Consistency and ownership rules

-   A town is authoritative for its own local world state.
-   Agents can propose actions; the World Engine validates them.
-   Cross-town changes require an agreed protocol, such as a proposal,
    acceptance and transaction confirmation.
-   Events are immutable records; corrections should be represented by
    compensating events.
-   Duplicate network messages must not apply a transaction twice.
-   A disconnected town should preserve local state and queue eligible
    outbound messages.
-   Reconnection must reconcile pending messages and transaction status
    safely.

For the first prototype, use a simple simulation-round or tick protocol
to make experiments understandable. A later version can move toward more
asynchronous execution. Do not claim the system is fully distributed or
strongly consistent until its failure and conflict behaviour has been
implemented and tested.

## 7. Suggested repository layout

``` text
distributed-society/
├── apps/
│   ├── town-desktop/
│   │   ├── electron/
│   │   ├── preload/
│   │   └── renderer/
│   └── monitor-desktop/
│       ├── electron/
│       ├── preload/
│       └── renderer/
├── services/
│   ├── town-runtime/
│   ├── world-engine/
│   ├── agent-runtime/
│   ├── model-adapters/
│   ├── network/
│   ├── event-store/
│   ├── observation/
│   └── emergence-analysis/
├── packages/
│   ├── shared-types/
│   ├── event-schemas/
│   ├── agent-contracts/
│   └── simulation-rules/
├── configs/
│   ├── towns/
│   ├── agents/
│   └── experiments/
├── docs/
└── README.md
```

This is a logical layout. It can begin as a modular monolith in one
repository and be split into separate processes as the prototype
matures.

## 8. Implementation phases

### Phase 1 --- Single-town simulation

-   Run one town on one PC.
-   Create a small population of agents.
-   Implement world state, needs, memory and structured actions.
-   Validate actions through the World Engine.
-   Persist state and events.
-   Run without a 3D renderer.

### Phase 2 --- Town desktop

-   Add Electron main/preload/renderer separation.
-   Display the town, agents, resources and event timeline.
-   Add start, pause, resume and safe shutdown controls.

### Phase 3 --- Multiple towns

-   Run separate town instances on separate PCs.
-   Add peer identity and network message contracts.
-   Implement cross-town communication and a safe transaction protocol.
-   Test disconnect/reconnect and duplicate messages.

### Phase 4 --- Observation station

-   Stream event copies to the monitor PC.
-   Build global timelines and interaction graphs.
-   Add passive group-level pattern analysis.

### Phase 5 --- Controlled experiments

-   Compare single-model and heterogeneous-model configurations.
-   Compare isolated towns with connected towns.
-   Vary memory, incentives, communication topology and resource
    conditions.
-   Repeat runs with documented configurations and seeds where possible.

## 9. Research and reproducibility requirements

For every run, preserve:

-   Simulation and town configuration.
-   Agent identities, role definitions and model assignments.
-   Model name/version and inference settings.
-   System prompt and policy version.
-   World rules, initial resources and environment settings.
-   Random seeds where applicable.
-   Simulation clock/tick settings.
-   Event logs and analysis version.

LLM outputs and distributed timing can be stochastic. A seed alone may
not guarantee identical results. Report the configuration and repeat
runs rather than claiming perfect determinism.

Measure individual, town-level and society-level outcomes separately.
Agreement is not automatically groupthink; evaluate whether convergence
is supported by evidence and whether independent information was
preserved.

## 10. Core design rule

**The simulation creates conditions; agents make local decisions;
group-level behaviour is observed rather than scripted.**

The Electron application presents and controls the environment, but
autonomy belongs to the Agent Runtime and consistency belongs to the
World Engine.
