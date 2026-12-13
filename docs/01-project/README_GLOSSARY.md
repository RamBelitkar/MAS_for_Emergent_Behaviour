# Glossary

**Status:** Design

## 1. Purpose and scope

One definition for every term used across the documentation. When another document uses one of these words, it means exactly what is written here. If a document needs a different meaning, it must define a new term rather than reuse one of these.

## 2. Simulation terms

| Term | Definition |
|---|---|
| **Society** | The whole simulated world: every town, agent and connection taking part in one run. |
| **Run** | One execution of the society from an initial configuration until it is stopped. Identified by `simulation_id` (e.g. `society-run-001`). |
| **Experiment** | A set of runs that compare conditions. Described by an experiment manifest (see [README_EXPERIMENT_PROTOCOL](../05-research/README_EXPERIMENT_PROTOCOL.md)). |
| **Condition** | One configuration of the independent variables inside an experiment (e.g. "connected towns, mixed models"). |
| **Town** | A simulated settlement with its own population, map, resources, rules and history. One town runs on one PC. Identified by `town_id` (e.g. `town-a`). |
| **Town Runtime** | The process on a PC that runs one town: clock, scheduler, World Engine, Agent Runtime, storage, network node. |
| **World Engine** | The component that validates proposed actions against world state and rules, and applies accepted ones atomically. The only writer of objective world state. |
| **World state** | Objective facts of a town: locations, inventories, resource nodes, institutions, rules in force. Owned by the World Engine. |
| **Tick** | The smallest unit of simulation time. All durations are expressed in ticks. |
| **Round** | A group of ticks after which towns exchange a synchronisation heartbeat (see [README_DISTRIBUTED_ARCHITECTURE](../04-network/README_DISTRIBUTED_ARCHITECTURE.md)). |
| **Day / season** | In-world calendar units made of ticks, configured per run (e.g. 24 ticks = 1 day). |
| **Checkpoint** | A saved snapshot of a town's complete state at a tick, kept for restores, forks and replay checks. |
| **Current snapshot** | The town's complete state after the last committed tick, written in the same transaction as that tick's events; `--resume` continues from it. |
| **Knowledge view** | What an LLM agent knows besides its observation: the public map with travel times, its known resource spots and recipes, and structure costs. Built by the town runtime from the world state each cycle. |
| **Mind state** | An agent's subjective state between cycles: beliefs, goals, plan, assessments of others, people met, recent intents. Written only by `mas/agents`; part of the town snapshot. |
| **Decision lost** | A decision opportunity that produced no proposal: model server down, runtime error, or the town stopped or crashed while it was in flight (`agent.decision_lost`). |
| **Noise floor** | In the trait sensitivity test, the difference between two groups with identical traits; a trait effect counts only above it. |
| **Holding** | An amount of one resource held by one holder (agent, node, escrow, market order); all items in a town are holdings. |

## 3. Agent terms

| Term | Definition |
|---|---|
| **Agent** | An autonomous member of a town with a persistent identity, state, memory and relationships. Identified by `agent_id` (e.g. `agent-town-a-014`). The agent is not the model. |
| **Agent Runtime** | The component that schedules agents' decision cycles, builds their context, calls the model and submits their proposals. |
| **Decision cycle** | One pass of perceive → update → goals → plan → decide → propose → learn for one agent. |
| **Observation packet** | The partial view of the world given to an agent at the start of a decision cycle. |
| **Action proposal** | The structured request an agent returns ("gather 1 wood from node X"). It has no effect until the World Engine accepts it. |
| **Outcome** | The World Engine's answer to a proposal: `accepted`, `partial`, `rejected`, `failed` or `pending`. |
| **Belief** | Something the agent thinks is true, with a confidence and source. Subjective, may be wrong. |
| **Goal** | Something the agent intends to achieve, with priority and status. Created and revised by the agent. |
| **Need** | A pressure from the agent's body or situation (food, safety, belonging, knowledge), value 0–1, updated by deterministic rules. |
| **Trait** | A stable personality parameter (e.g. risk tolerance), set at creation, see [README_AGENT_PERSONALITY](../02-agents/README_AGENT_PERSONALITY.md). |
| **Memory** | A stored record of an experience, fact, or social history. See [README_AGENT_MEMORY](../02-agents/README_AGENT_MEMORY.md). |
| **Role / capability profile** | A starting set of skills and permitted actions (`role_id`). Not a script. |
| **Subagent** | An internal helper call (planner, summariser…) made on behalf of one agent. It has no identity of its own. |
| **Agent vocabulary** | The neutral names agents see for mechanics whose internal names are outcome words: `group.*` for `institution.*` actions, `proposal.make`/`proposal.vote` for `governance.*`, `no_objection` for `consensus` (`mas/contracts/vocabulary.py`). |
| **Model profile** | A named configuration of a model and its inference settings (`model_profile_id`). |
| **Open-weight model** | A language model whose weights can be downloaded and run locally (Qwen3, Gemma 3, DeepSeek-R1, Phi-4, Mistral). The only kind used; see [README_OPEN_MODELS](../02-agents/README_OPEN_MODELS.md). |
| **Thinking (reasoning) mode** | Reasoning text a model writes before its answer (`<think>…</think>`). Set per profile (`thinking: off/on/default`); the text is stripped and never stored, only its token count. |
| **Mock agent** | A rule-based agent that uses no LLM. Used for tests, calibration and development. |

## 4. Network terms

| Term | Definition |
|---|---|
| **Peer** | Another town's network node. |
| **Envelope** | The signed wrapper around every message sent between towns or to the observer. |
| **Outbox** | A durable queue of messages waiting to be delivered and acknowledged. |
| **Idempotency key** | An ID that lets a receiver recognise and ignore a duplicate message. |
| **Cross-town transaction** | A change that involves two towns (trade, migration), completed by the propose → accept → commit protocol. |
| **Partition** | A period when some towns cannot reach others. |
| **Link** | The connection between two towns' net nodes; `connected` or `disconnected`, logged as `network.peer_connected` / `network.peer_disconnected`. |
| **Road closed** | How agents see a link that has been down for longer than `road_closed_after` ticks: a world fact, and cross-town actions to that town are rejected (`cross_town_unreachable`). |
| **Export / import** | Items leaving a town in a cross-town trade or migration are destroyed with cause `export`; arriving ones are created with cause `import`. Across all towns, imports equal exports minus items still in flight. |
| **Remote view** | What a town knows about another town from its public news (profile, prices), always with the tick it describes (`as_of_tick`). |
| **Inbox processed** | The record of envelopes a town has already applied (by sender and idempotency key), used to drop duplicates. |
| **Discovery** | How a town finds the address of an allowed peer: a static URL in config, or mDNS on the LAN. Trust always comes from the pinned key. |
| **Topology** | Which towns are allowed to talk to which. An experimental variable. |
| **Offline-first** | A town never needs the network to run: with its peers or the observer unreachable it keeps ticking and keeps what it has to send (outbox, event log), which is sent automatically on reconnection. |
| **Start gate** | At tick 0 of a new run a networked town waits until every peer is connected, at most `distributed.start_gate_s`, so towns on different PCs start together. |
| **Catch-up** | A town more than one round behind a connected peer (after a crash and resume) runs without clock pacing until it is level (`distributed.catch_up`). |
| **Connectivity** | The town's view of its links in the local API (`/status` → `connectivity`): `online`, `partial`, `offline` or `standalone`, with queued messages per peer and events not yet acknowledged by the observer. Shown as the connection strip on the town screen. |
| **Lab file** | `configs/lab/lab.yaml`: the LAN address, port and public key of every town PC and the observer PC for one shared run; `python -m mas.lab init` writes it and derives every PC's config from it. |
| **Lab bundle** | The folder `mas.lab init` writes for one PC (`keys/lab-bundles/<id>/`): that PC's private key and the generated configs, carried to the PC by USB stick and installed with `mas.lab install`. |
| **Setup file** | A lab bundle as one file, `<id>.maslab` (a zip): what the installed app imports to become a town PC; the monitoring PC makes one per town with "Create the lab". It holds that PC's private key. See [README_INSTALLATION](../07-operations/README_INSTALLATION.md). |
| **mas-node** | The frozen Python program inside the installer (`town`, `observer`, `lab`, `keys` sub-commands), so lab PCs need no Python. |
| **Display mode** | The desktop app on a town PC's own screen (`--display`): full screen, pixel town view, larger connection strip, no display sleep. |

## 5. Research terms

| Term | Definition |
|---|---|
| **Interaction rate** | Interactions between residents (messages to someone, trades, gifts, promises, theft attempts) per active resident per day, counted in half-day windows and shown on the town screen as a 2-day average. A descriptive count, not an observer metric. See [README_TOWN_DASHBOARD](../06-desktop/README_TOWN_DASHBOARD.md) §3.1. |
| **Event** | An immutable, structured record of something that happened. See [README_EVENT_PROTOCOL](../04-network/README_EVENT_PROTOCOL.md). |
| **Observer** | The separate PC/process that receives copies of events and analyses them. Passive (read-only) unless an experiment enables mitigation. |
| **Metric** | A number computed from events over a time window (e.g. Gini coefficient of wealth at tick 500). |
| **Detector** | A rule or model that looks at metric time series and events and reports a candidate pattern with evidence and confidence. |
| **Emergent behaviour** | A group-level pattern that (1) is not written into any agent's prompt, rule or role, (2) arises from interactions among agents, and (3) can be measured at the group level but not at the level of a single agent. |
| **Candidate pattern** | A detector's report. Not proof of emergence until checked against controls. |
| **Planted pattern** | A pattern deliberately produced by mock agents to test whether a detector can find it. |
| **Intervention** | A deliberate change made by the mitigation engine during a run. Only allowed in conditions that enable it. |
| **Observer link** | The connection a town opens to the observer to push its committed events as signed batches. The observer answers only with acks and resend requests. See [README_OBSERVER_SYSTEM](../05-research/README_OBSERVER_SYSTEM.md) §3. |
| **State sample** | A `town.state_sampled` event: a town's per-agent status, stocks and node levels every few ticks, sent only to the observer so it can draw towns and compute stock-based metrics. Not used by replay. |
| **Recommendation** | What the observer would suggest doing about a candidate pattern (e.g. "a harvest limit at the depleted node"). Recorded with `applied: false`; in baseline runs it is never sent anywhere. |
| **Early warning** | A prediction that an agent will be incapacitated within the horizon; scored afterwards as caught (with lead time), missed or false alarm. |
| **Attribution** | After an agent goes down, the ranked list of agents and conditions that contributed (thefts, refusals, sanctions, scarcity, exhaustion). |
| **Pixel town view** | The pixel-art drawing of a town in the town app and the observer dashboard. Cosmetic only: it shows reported data and animates movement between reports, and is never used for analysis. |
| **Baseline** | A condition with no intervention and the passive observer. |
| **Manifest** | The file that records everything needed to reproduce a run: configs, seeds, model versions, code commit. |
| **Double opt-in** | The two switches an intervention needs before it changes a town: `mitigation.enabled` in the observer config and the intervention's type in the town's `mitigation.allowed_types` (empty by default). See [README_MITIGATION_ENGINE](../05-research/README_MITIGATION_ENGINE.md). |
| **Dataset card** | `DATASET_CARD.md` next to an experiment's exported runs: purpose, conditions, models, software versions, known issues, fields, licence. See [README_DATA_COLLECTION](../05-research/README_DATA_COLLECTION.md) §6. |
| **Run health** | `run_health.json` of an exported run: events missing at the observer, gaps, invalid-output rate, faults, checkpoint cross-check; a run with problems is *degraded* and excluded from the primary analysis. |
| **Manipulation check** | A measurement showing that a condition changed what it was meant to change (e.g. cross-town messages in a connectivity experiment), reported apart from the hypothesis test. |
| **Leave-one-run-out** | Evaluation where each run in turn is held out for testing and the model is trained on the others, so no run is in both train and test. |
| **Social-only evidence** | A belief change whose cited evidence is only messages from others (no own observation, result or memory); the conformity detector's signal. |

## 6. ID formats

| Entity | Format | Example |
|---|---|---|
| Run | `society-run-<nnn>` or `run-<ulid>` | `society-run-001` |
| Town | `town-<letter or slug>` | `town-a` |
| Agent | `agent-<town_id>-<nnn>` | `agent-town-a-014` |
| Event | `evt-<ulid>` | `evt-01JF3Z…` |
| Message | `msg-<ulid>` | |
| Proposal / transaction | `prop-<ulid>` / `tx-<ulid>` | |
| Memory | `mem-<ulid>` | |
| Goal | `goal-<ulid>` | |
| Belief | `blf-<ulid>` | |
| Commitment | `cmt-<ulid>` | |
| Market order | `ord-<ulid>` | |
| Structure | `struct-<ulid>` | |
| Rule | `rule-<ulid>` | |
| Governance proposal | `gprop-<ulid>` | |
| Checkpoint | `ckpt-<ulid>` | |
| Network envelope | `env-<ulid>` | |
| Detected pattern | `pat-<ulid>` | |
| Embedding vector | `vec-<ulid>` | |
| Institution | `inst-<town_id>-<ulid>` | `inst-town-a-01JF3Z…` |
| Location | `loc-<slug>` | `loc-district-north` |
| Resource node | `node-<slug>` | `node-forest-north-02` |

All formats are enforced by `mas/contracts/ids.py`; a ULID is 26 Crockford base-32 characters. ULIDs are used because they sort by creation time and need no central counter. The agent ID keeps its original town even if the agent migrates; the agent's *current* town is a separate field.

## 7. Core research-safety rules

These rules are repeated in every document they apply to:

1. **Conditions are configured, outcomes are observed.** No prompt, role or rule may name the group outcome being studied (cooperation, conformity, collusion…).
2. **The LLM never writes world state.** It proposes; the World Engine decides.
3. **No chain-of-thought is stored.** Only short decision summaries (`intent_summary`) and observable actions.
4. **The observer is passive in baseline conditions.** Nothing it computes reaches agents.

## 8. Related documents

- [README_ARCHITECTURE](README_ARCHITECTURE.md)
- [README_ARCHITECTURE_ELECTRON](README_ARCHITECTURE_ELECTRON.md) (original design)
- [README_AGENT_ROLES_AND_WORKING](../02-agents/README_AGENT_ROLES_AND_WORKING.md) (original agent design)
