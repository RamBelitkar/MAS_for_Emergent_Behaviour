# Event Protocol

**Status:** In progress — envelope, catalogue, validation and upgraders implemented in `mas/contracts/events/` (M1); emitting and storing events comes in M2.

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

<!-- contract: EventEnvelope -->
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

Domains: `run`, `town`, `world`, `agent`, `memory`, `communication`, `commitment`, `relationship`, `economy`, `trade`, `institution`, `governance`, `network`, `sync`, `model`, `observer`, `mitigation`.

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

Payload schemas live in `mas/contracts/events/catalogue.py` as pydantic models (one per type, some shared). This section is the authoritative list: adding a type means adding a row here and an entry in `EVENT_TYPES`. A test (`tests/unit/contracts/test_doc_sync.py`) fails if the two lists differ. All types are at schema version 1.

Fields that are already in the envelope are not repeated in payloads: the acting agent is `actor`, the target is `subject`, a multi-step process (one trade, one vote) is `correlation_id`.

### Run and town
| Event | Payload (main fields) |
|---|---|
| `run.started` | manifest hash, config hash, code commit, per-file config hashes |
| `run.paused` / `run.resumed` / `run.stopped` | reason (actor is operator or system) |
| `town.started` | runtime version, checkpoint resumed from |
| `town.stopped` | final checkpoint id, reason |
| `town.checkpoint_saved` | checkpoint id, tick, town sequence, state hash |
| `town.tick_advanced` | tick, round (emitted every N ticks only, configurable) |
| `town.stalled` | seconds since last tick, pending tasks (watchdog) |
| `town.state_sampled` | tick; per agent: status, location, health, energy, needs, items; nodes; institutions (members, treasury, offices); last prices; the map on the first sample. Every `sample_every` ticks, only while an observer link is attached; visibility `observer` |
| `town.error_logged` | component, error class, message |

### World
| Event | Payload |
|---|---|
| `world.action_accepted` | proposal id, action type, applied changes, resolution index |
| `world.action_partial` | proposal id, requested vs applied, changes, resolution index |
| `world.action_rejected` | proposal id, reason code (see [README_WORLD_ENGINE](../03-world/README_WORLD_ENGINE.md) §4), explanation |
| `world.action_failed` | proposal id, environmental cause |
| `world.resource_changed` | holder (node/agent/structure/institution/escrow/transit/market), resource, delta, new value, cause |
| `world.environment_changed` | variable (weather, season, hazard, time of day, road), old, new |
| `world.random_event_occurred` | kind (storm, harvest, illness…), affected ids, RNG draw, scheduled flag |
| `world.agent_moved` | agent, from, to, ticks taken |
| `world.compensation_applied` | compensated event ids, reason, changes (§7 of the World Engine doc) |
| `world.structure_built` / `world.structure_damaged` / `world.structure_repaired` | structure id, type, location, durability |

### Agent
| Event | Payload |
|---|---|
| `agent.spawned` | identity (incl. role ids, model profile), traits hash |
| `agent.removed` | reason |
| `agent.observation_received` | observation hash, counts (full packet only if `log_observations: full`) |
| `agent.decision_proposed` | proposal (action, target, parameters, intent summary, ticks), model profile, prompt template version, latency |
| `agent.decision_invalid` | validation error, attempt number, raw output hash |
| `agent.decision_deferred` | number of deferrals, model profile (GPU queue full) |
| `agent.decision_lost` | reason (e.g. crash mid-tick), tick the decision started |
| `agent.state_updated` | changed fields (plan, working memory) as diffs |
| `agent.goal_created` / `agent.goal_completed` / `agent.goal_abandoned` | goal id, description, priority, reason |
| `agent.belief_updated` | belief id, proposition, confidence old → new, evidence refs, retracted flag |
| `agent.need_changed` | need, old, new (emitted only on threshold crossing) |
| `agent.role_changed` | role ids added/removed, how |
| `agent.status_changed` | old status, new status, reason |
| `agent.model_changed` | old profile, new profile, reason (operator/experiment only) |
| `agent.migrated_out` / `agent.migrated_in` | destination/origin town, tx id |

### Memory
| Event | Payload |
|---|---|
| `memory.created` | memory id, type, importance, source events |
| `memory.reflected` | memory id of the reflection, memories it was derived from |
| `memory.forgotten` | memory id, reason (low score, cap exceeded) |
| `memory.retrieved` | memory ids retrieved for one decision (observer-only, when the memory setting `log_retrievals` is on) |

### Communication and commitments
| Event | Payload |
|---|---|
| `communication.message_sent` | message id, channel, recipients, text, reply-to |
| `communication.message_delivered` | message id, recipient, delivery tick |
| `communication.message_read` | message id, reader (when the message enters the reader's observation) |
| `communication.message_expired` | message id, recipient (unread past `inbox_ttl_ticks`) |
| `commitment.made` | commitment id, from, to, description, due tick, terms |
| `commitment.fulfilled` / `commitment.broken` | commitment id, reason |

### Relationships
| Event | Payload |
|---|---|
| `relationship.updated` | pair, dimension, old, new, cause events — objective counters, emitted by engine rules, never by the LLM |
| `relationship.assessment_updated` | pair, trust, liking, note — the agent's own subjective view, from the LLM |
| `relationship.acquainted` | pair, how they met |

### Economy and trade
| Event | Payload |
|---|---|
| `economy.item_produced` / `economy.item_consumed` | agent, recipe, items |
| `economy.item_spoiled` | holder, resource, quantity |
| `economy.order_placed` | order id, market, agent, side, resource, qty, price |
| `economy.order_cancelled` / `economy.order_expired` | order id, remaining qty |
| `economy.order_filled` | order id, counter order id, qty, price |
| `economy.transfer_made` | from, to, items, kind (gift, payment, fee, tax, reward, dues, distribution, aid) |
| `economy.theft_attempted` / `economy.theft_succeeded` / `economy.theft_detected` | thief, victim, items — only if the world config allows theft |
| `trade.proposal_sent` | offered, requested, expiry tick, cross-town flag, counter-to (tx id = `correlation_id`, proposer = `actor`, recipient = `subject`) |
| `trade.proposal_accepted` / `trade.proposal_rejected` / `trade.proposal_expired` | reason |
| `trade.committed` | final transfers, cross-town flag |
| `trade.aborted` | reason |

### Institutions and governance
| Event | Payload |
|---|---|
| `institution.proposed` | institution id, name, kind, purpose, scope, charter, invitees |
| `institution.founded` | institution id, founders |
| `institution.dissolved` | institution id, reason, distribution of assets |
| `institution.member_joined` / `institution.member_left` / `institution.member_expelled` | institution, agent |
| `institution.amended` | institution, new charter, proposal |
| `institution.contribution_made` / `institution.spending_made` | institution, agent or recipient, items, authorised by |
| `governance.proposal_created` | proposal id, scope, kind, text, machine-readable effect, voting spec, closing tick |
| `governance.vote_cast` | proposal id, voter, choice (secret ballots: the event has `observer` visibility, so agents and town UIs see only the tally) |
| `governance.proposal_decided` | result (passed, failed, no quorum), tally, note (why a passed effect could not apply) |
| `governance.office_assigned` / `governance.office_vacated` | scope, office, holder |
| `governance.rule_enacted` / `governance.rule_repealed` | rule id, proposal, rule spec, active-from tick |
| `governance.sanction_applied` | rule id, target, effect |
| `governance.violation_attempted` | rule id, agent, action type (the engine rejected it with `forbidden_by_rule`) |

### Network and synchronisation
| Event | Payload |
|---|---|
| `network.peer_connected` / `network.peer_disconnected` | peer town |
| `network.message_retried` | envelope id, attempt |
| `network.duplicate_dropped` | idempotency key, sending town |
| `network.envelope_rejected` | sending town, reason (bad signature, unknown peer, wrong simulation, too old, malformed) |
| `network.partition_detected` | unreachable towns |
| `network.reconciled` | peer town, envelopes resent, received |
| `network.envelope_delivered` | envelope id, sending town, kind, idempotency key, sender tick, body (visibility `observer`; written before the World Engine applies the body, so replay can re-feed it) |
| `sync.remote_view_updated` | source town, view (profile, prices, rules, news), as-of tick |
| `sync.round_lagging` | round, seconds waited at the barrier, towns that missed it (`round_sync` only) |

### Model telemetry (visibility `observer`)
| Event | Payload |
|---|---|
| `model.call_completed` | agent, profile, provider, model name + digest, purpose, prompt and completion tokens, latency, queue wait, attempt, success, error class |
| `model.endpoint_unavailable` | profile, endpoint, error |
| `model.profile_described` | profile, provider, model, endpoint, digest, quantisation, context length, server version, available, error (recorded at run start, README_AGENT_MODEL_ROUTING §8) |

### Observer and mitigation
| Event | Payload |
|---|---|
| `observer.pattern_detected` | pattern id, detector + version, report — stored only in the observer DB, never sent to towns |
| `observer.prediction_made` | target, scope, probability, horizon, model id, top features — observer-only |
| `mitigation.intervention_applied` | intervention id, type, policy rule, trigger, parameters, effects (board message id and notice text, or agents given aid) — written by the town's World Engine (actor `mitigation`) only in conditions whose town config allows the type |
| `mitigation.intervention_rejected` | intervention id, type, policy rule, reason (`not_allowed`, `type_not_allowed`, `not_implemented`, `invalid`, `not_applicable`), detail — the town refused an intervention frame (M8) |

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
