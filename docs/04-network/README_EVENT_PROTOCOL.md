# Event Protocol

**Status:** Design

## 1. Purpose and scope

Every meaningful thing that happens in the society becomes an **event**: an immutable, structured record. Events are the single source for persistence, replay, network exchange, the observer and research datasets. This document defines the event envelope, naming, ordering, versioning and the full event catalogue.

It extends §5 of [README_ARCHITECTURE_ELECTRON](../01-project/README_ARCHITECTURE_ELECTRON.md) and §12 of [README_AGENT_ROLES_AND_WORKING](../02-agents/README_AGENT_ROLES_AND_WORKING.md).

## 2. Concepts

- **Event** — a fact that has happened. Never edited, never deleted. A correction is a new *compensating* event.
- **Envelope** — the common fields every event carries.
- **Payload** — the event-type-specific body, validated by a schema per type.
- **Causal reference** — the ID(s) of earlier events, messages, proposals or transactions that caused this event.
- **Visibility** — who may see the event: `private` (owner agent only), `town` (agents in the town), `public` (all towns), `observer` (observer only, e.g. model telemetry).

## 3. Envelope

```json
{
  "event_id": "evt-01JF3ZQ8K7M2X9V4T6B1N0C5RD",
  "schema_version": 1,
  "simulation_id": "society-run-001",
  "source_town_id": "town-a",
  "town_sequence": 1842,
  "lamport": 5531,
  "simulation_tick": 91,
  "round": 9,
  "occurred_at": "2026-12-09T10:30:00.120Z",
  "event_type": "trade.proposal_sent",
  "actor": { "kind": "agent", "id": "agent-town-a-014" },
  "subject": { "kind": "agent", "id": "agent-town-b-003", "town_id": "town-b" },
  "visibility": "public",
  "causes": ["evt-01JF3ZQ8K7DT7M1EV8N2FW9P3G", "prop-01JF3ZQ8K7M1EV8N2FW9P3GXAQ"],
  "correlation_id": "tx-01JF3ZQ8K7V8N2FW9P3GXAQ4HY",
  "payload": {
    "offered": { "grain": 5 },
    "requested": { "tools": 2 },
    "expires_at_tick": 101
  },
  "experiment": { "experiment_id": "exp-connectivity", "condition_id": "connected", "repeat": 2 }
}
```

| Field | Rule |
|---|---|
| `event_id` | ULID, globally unique, created by the source town. |
| `schema_version` | Version of the payload schema for this `event_type`. |
| `source_town_id` | Town whose runtime created the event. Only that town may create events with its ID. |
| `town_sequence` | Strictly increasing per town, no gaps. Lets receivers detect missing events. |
| `lamport` | Lamport clock: `max(local, received) + 1`. Gives a causal order across towns. |
| `simulation_tick`, `round` | Simulation time when the event happened. |
| `occurred_at` | Wall-clock UTC time. For information only; never used for ordering. |
| `actor` | Who caused it: `agent`, `world` (engine/environment), `town` (runtime), `institution`, `operator` (human), `mitigation`. |
| `subject` | Optional target entity. |
| `causes` | IDs of earlier events/messages/proposals. Empty list for spontaneous world events. |
| `correlation_id` | Groups all events of one multi-step process (one trade, one vote). |
| `experiment` | Copied from the run manifest so every event is self-describing in datasets. |

**Ordering rule.** Within one town, order by `town_sequence`. Across towns, order by `(lamport, source_town_id, town_sequence)`. Timestamps are never used for ordering.

## 4. Naming

`<domain>.<subject>_<verb in past tense>` — all lowercase, snake_case after the dot.

Domains: `run`, `town`, `world`, `agent`, `memory`, `communication`, `relationship`, `economy`, `trade`, `institution`, `governance`, `network`, `model`, `observer`, `mitigation`.

The names in the two original documents map to this scheme as follows:

| Original name | Canonical name |
|---|---|
| `agent.goal.created` | `agent.goal_created` |
| `agent.goal.completed` | `agent.goal_completed` |
| `agent.goal.abandoned` | `agent.goal_abandoned` |
| `agent.observation.received` | `agent.observation_received` |
| `agent.decision.proposed` | `agent.decision_proposed` |
| `trade.proposed` | `trade.proposal_sent` |
| `town.resource_changed` | `world.resource_changed` |
| `town.environment_changed` | `world.environment_changed` |

## 5. Event catalogue

Payload schemas live in `mas/contracts/events/` as pydantic models (one per type). This table is the authoritative list; adding a type means adding a row here and a model there.

### Run and town
| Event | Payload (main fields) |
|---|---|
| `run.started` | manifest hash, config hashes, code commit |
| `run.paused` / `run.resumed` / `run.stopped` | reason, actor (operator/system) |
| `town.started` / `town.stopped` | runtime version, checkpoint id |
| `town.checkpoint_saved` | checkpoint id, tick, state hash |
| `town.tick_advanced` | tick, round (emitted every N ticks only, configurable) |

### World
| Event | Payload |
|---|---|
| `world.action_accepted` | proposal id, action type, applied changes |
| `world.action_partial` | proposal id, requested vs applied |
| `world.action_rejected` | proposal id, reason code (see [README_WORLD_ENGINE](../03-world/README_WORLD_ENGINE.md)) |
| `world.action_failed` | proposal id, environmental cause |
| `world.resource_changed` | node/inventory id, resource, delta, new value, cause |
| `world.environment_changed` | variable (weather, season, hazard), old, new |
| `world.random_event_occurred` | kind (storm, harvest, illness…), affected ids, seed draw |
| `world.agent_moved` | agent, from, to, ticks taken |

### Agent
| Event | Payload |
|---|---|
| `agent.spawned` / `agent.removed` | identity, traits hash, role ids / reason |
| `agent.observation_received` | observation hash, counts (not the full packet unless `log_observations: full`) |
| `agent.decision_proposed` | proposal (action, target, parameters), `intent_summary`, model profile, latency |
| `agent.decision_invalid` | validation error, retry number, raw output hash |
| `agent.state_updated` | changed fields (beliefs/goals/relationship assessments), as diffs |
| `agent.goal_created` / `agent.goal_completed` / `agent.goal_abandoned` | goal id, description, priority |
| `agent.belief_updated` | belief id, proposition, confidence old → new, evidence refs |
| `agent.need_changed` | need, old, new (emitted only on threshold crossing) |
| `agent.role_changed` | role ids added/removed, how |
| `agent.migrated_out` / `agent.migrated_in` | destination/origin town, tx id |

### Memory
`memory.created`, `memory.reflected` (summary memory created from others), `memory.forgotten` — memory id, type, importance, source events.

### Communication
| Event | Payload |
|---|---|
| `communication.message_sent` | message id, channel, recipients, text, language, length |
| `communication.message_delivered` | message id, recipient, delivery tick |
| `communication.message_read` | message id, reader (when the message enters the reader's observation) |

### Relationships
`relationship.updated` — pair, dimension (trust, familiarity, affinity), old, new, cause events. Emitted by engine rules, not by the LLM directly.
`relationship.assessment_updated` — the agent's own subjective view, from the LLM.

### Economy and trade
| Event | Payload |
|---|---|
| `economy.item_produced` / `economy.item_consumed` | agent, recipe, inputs, outputs |
| `economy.order_placed` / `economy.order_cancelled` / `economy.order_filled` | market id, side, resource, qty, price |
| `trade.proposal_sent` | tx id, from, to, offered, requested, expiry |
| `trade.proposal_accepted` / `trade.proposal_rejected` / `trade.proposal_expired` | tx id, by |
| `trade.committed` / `trade.aborted` | tx id, final transfers / reason |
| `economy.transfer_made` | from, to, resource, qty (gift, payment, tax) |
| `economy.theft_attempted` / `economy.theft_succeeded` / `economy.theft_detected` | only if the world config allows theft |

### Institutions and governance
| Event | Payload |
|---|---|
| `institution.proposed` / `institution.founded` / `institution.dissolved` | id, kind, charter, founders |
| `institution.member_joined` / `institution.member_left` | institution, agent |
| `governance.proposal_created` | proposal id, kind (rule, office, budget), text, author |
| `governance.vote_cast` | proposal id, voter, choice (secret ballots record only that a vote was cast; choice is stored observer-only) |
| `governance.proposal_decided` | result, tally |
| `governance.office_assigned` / `governance.office_vacated` | office, holder |
| `governance.rule_enacted` / `governance.rule_repealed` | rule id, machine-readable effect |
| `governance.sanction_applied` | rule id, target, effect |

### Network
`network.peer_connected`, `network.peer_disconnected`, `network.message_retried`, `network.duplicate_dropped`, `network.partition_detected`, `network.reconciled`.

### Model telemetry (visibility `observer`)
`model.call_completed` — agent, profile, provider, model name + digest, prompt tokens, completion tokens, latency ms, attempt, success.

### Observer and mitigation
`observer.pattern_detected` (stored only in the observer DB, never sent to towns), `mitigation.intervention_applied` (sent to a town only in conditions that allow it).

## 6. Versioning

- Each `event_type` has its own `schema_version`, starting at 1.
- Adding an optional field: no version change.
- Renaming, removing or changing meaning: bump the version and add an upgrader in `mas/contracts/events/upgrade.py` so old logs can still be read.
- Readers must reject unknown versions rather than guess.

## 7. Size and privacy rules

- Payload limit 16 KB. Long texts (messages) are capped by the communication rules.
- Never store chain-of-thought. `intent_summary` ≤ 200 characters.
- Prompts are stored by hash plus template version; full prompts only when `logging.store_prompts: true` (debug runs).
- Private events are never sent to other towns. The observer receives all events (it is the research instrument), but stores visibility so analyses can separate what agents could see from what happened.

## 8. Config keys

```yaml
events:
  tick_event_every: 10          # emit town.tick_advanced every N ticks
  log_observations: summary     # none | summary | full
  store_prompts: false
  max_payload_bytes: 16384
```

## 9. Interfaces

- Produced by: World Engine, Agent Runtime, Town Runtime, network node, mitigation engine.
- Stored by: [README_DATABASE](../07-operations/README_DATABASE.md) (`events` table, append-only).
- Sent to peers: only `visibility: public` events and protocol messages ([README_PEER_TO_PEER_NETWORK](README_PEER_TO_PEER_NETWORK.md)).
- Sent to observer: all events ([README_OBSERVER_SYSTEM](../05-research/README_OBSERVER_SYSTEM.md)).

## 10. Implementation notes

- `mas/contracts/events/envelope.py` — `EventEnvelope` pydantic model.
- `mas/contracts/events/catalogue.py` — `EVENT_TYPES: dict[str, type[BaseModel]]`.
- `mas/town/events.py` — `EventBus.emit()` assigns `event_id`, `town_sequence`, `lamport`, writes to storage in the same transaction as the state change, then publishes to subscribers (UI, network, observer stream).

## 11. Acceptance criteria

- Every event in storage validates against its schema.
- `town_sequence` has no gaps after a crash and restart.
- Replaying a town's event log from an empty state reproduces the same current-state tables (hash match).
- An unknown event type or version is rejected with a logged error.

## 12. Open questions

- Should `agent.observation_received` be stored in full for some runs to support counterfactual analysis? (Storage cost vs value.)
- Secret ballot: is storing individual votes observer-only acceptable for the ethics of the study design? Decide in [README_GOVERNANCE](../03-world/README_GOVERNANCE.md).
