# Database

**Status:** In progress (M2 town store; M6 outbox and inbox tables, schema v3; observer store in M7)

## 1. Purpose and scope

Persistence for towns and the observer: storage engine, schemas, the event log, current-state tables, migrations and access rules.

## 2. Choices

- **SQLite** per town (`data/<town_id>.sqlite`) and for the observer (`data/observer.sqlite`), WAL mode, `synchronous=NORMAL` (FULL during checkpoints), foreign keys on.
- **SQLAlchemy Core** (not ORM) behind repository classes, so storage can change later.
- **Alembic** migrations.
- **Parquet** for exported datasets; **DuckDB** for heavy offline queries.

## 3. Town schema (main tables)

**Event log (append-only)**
```sql
CREATE TABLE events (
  town_sequence   INTEGER PRIMARY KEY,
  event_id        TEXT UNIQUE NOT NULL,
  lamport         INTEGER NOT NULL,
  simulation_tick INTEGER NOT NULL,
  event_type      TEXT NOT NULL,
  schema_version  INTEGER NOT NULL,
  actor_kind TEXT, actor_id TEXT, subject_kind TEXT, subject_id TEXT,
  visibility      TEXT NOT NULL,
  correlation_id  TEXT,
  causes          TEXT,          -- JSON array
  payload         TEXT NOT NULL, -- JSON
  occurred_at     TEXT NOT NULL
);
CREATE INDEX ix_events_type_tick ON events(event_type, simulation_tick);
CREATE INDEX ix_events_actor ON events(actor_id, simulation_tick);
-- triggers reject UPDATE and DELETE on events
```

**Current state**
| Table | Key columns |
|---|---|
| `run_state` | simulation_id, tick, round, state, rng_states (blob), config_hash |
| `agents` | agent_id, origin_town, current_town, name, role_ids, traits (JSON), model_profile_id, status, location_id, energy, health, needs (JSON), working_memory (JSON), next_decision_tick |
| `agent_beliefs` | belief_id, agent_id, proposition, confidence, evidence (JSON), status |
| `agent_goals` | goal_id, agent_id, description, priority, status, plan (JSON) |
| `agent_knowledge` | agent_id, kind (node/recipe/agent), ref_id, since_tick |
| `assessments` | agent_id, other_id, trust, liking, note |
| `memories` | memory_id, agent_id, type, tick, summary, entities, importance, confidence, source, derived_from, last_accessed_tick, access_count, archived |
| `memory_vectors` | memory_id, model, dim, vector (blob) |
| `commitments` | commitment_id, from, to, terms, due_tick, status |
| `relationships` | agent_a, agent_b, counters (JSON), first_met_tick, last_interaction_tick |
| `locations`, `edges` | map |
| `nodes` | node_id, location_id, resource, level, capacity, regen (JSON) |
| `structures` | structure_id, type, location_id, owner, durability, storage (JSON) |
| `inventories` | owner_kind, owner_id, resource, qty |
| `escrow`, `transit` | reserved / in-transport items with tx id |
| `market_orders` | order_id, market_id, agent_id, side, resource, qty, price, placed_tick, status |
| `trades`, `xtx` | local trades; cross-town transaction state machines |
| `messages` | message_id, sender, recipients, channel, text, sent/delivered/read/expires ticks |
| `institutions`, `institution_members`, `institution_offices` | |
| `gov_proposals`, `gov_votes`, `rules` | |
| `activities` | ongoing multi-tick actions |
| `outbox`, `inbox_processed`, `observer_outbox_state` | networking |
| `remote_views` | data received from other towns, with as_of_tick |
| `checkpoints` | checkpoint_id, tick, town_sequence, state_hash, path |
| `system_metrics` | ts, cpu, ram, gpu_util, gpu_mem |

## 4. Observer schema

`runs`, `towns`, `events` (same columns + `source_town_id`, primary key `(source_town_id, town_sequence)`), `ingest_state` (per town highest contiguous sequence), materialised views (`v_agents`, `v_wealth`, `v_memberships`, …), `metrics`, `patterns`, `predictions`, `interventions`.

## 5. Access rules

- Only `mas/world` repositories write objective tables; only `mas/agents` repositories write subjective tables (`agent_beliefs`, `agent_goals`, `assessments`, `memories`). Enforced by module structure and a test that greps for write calls outside allowed modules.
- Every state write happens in a transaction that also appends its event(s) — via `UnitOfWork` (`with uow(tick) as tx: tx.apply(change); tx.emit(event)`).
- Readers (UI API, network) use read-only connections.

## 6. Migrations

- `alembic revision --autogenerate` from SQLAlchemy Core metadata in `mas/storage/schema.py`.
- A run records its schema revision; resuming a run on a newer schema requires a migration that preserves the event log unchanged.
- Event payload changes are handled by event upgraders ([README_EVENT_PROTOCOL](../04-network/README_EVENT_PROTOCOL.md) §6), not by migrating old events.

## 7. Performance notes

- Batch event inserts per tick within a transaction.
- Expected volume per town per run: ~50k–100k events — fine for SQLite.
- `VACUUM INTO` for snapshot files without blocking the writer for long.

## 7a. What M2 and M3 implement

The town store is deliberately smaller than §3 until queries need more:
- `events` exactly as in §3 plus an `envelope` column (the full envelope JSON), with the append-only triggers.
- `run_state` (one row): simulation id, seed, config hash, run state, tick, last `town_sequence` and Lamport time, and the **current state as one JSON snapshot** (world + scheduler) with its hash.
- `checkpoints`: checkpoint id, tick, `town_sequence`, state hash and the snapshot inline.
- `memories` (M3): one row per memory record (`memory_id`, `agent_id`, `tick`, `archived`, record JSON) and `memory_vectors` (`vector_id`, `memory_id`, `dim`, float32 blob). Changed rows are upserted in the tick's transaction; archived memories stay for research.
- The snapshot holds world, scheduler and (M3, LLM runs) the agent runtime state: minds (beliefs, goals, plan, assessments), decisions in flight, profile backoff.
- Python's `sqlite3` (WAL, `synchronous=NORMAL`) instead of SQLAlchemy/Alembic; a `meta.schema_version` row (now 2) guards against opening a store written by an incompatible version. Version-1 and 2 stores are upgraded in place (new tables only) when opened for writing.
- M6 (schema version 3): `outbox` (`envelope_id`, `to_town`, `link_seq`, `kind`, `idempotency_key`, signed envelope JSON, `created_tick`, `acked`) written in the tick's transaction, and `inbox_processed` (`from_town`, `idempotency_key`, `link_seq`, `envelope_id`, `processed_tick`) with a unique key per (from town, idempotency key) — the duplicate filter of [README_FAULT_TOLERANCE](../04-network/README_FAULT_TOLERANCE.md) §4. Read helpers for the local API: paged events by sequence and type, recent events, event counts.

The per-entity current-state tables of §3, SQLAlchemy Core and Alembic migrations are added when the local API (M5) and the observer (M7) need indexed queries; they will be projections of the snapshot and the event log, so no data is lost by starting small.

## 8. Implementation notes

`mas/storage/` — `schema.py`, `engine.py` (connections, pragmas), `uow.py`, `repositories/*.py`, `migrations/` (Alembic).

## 9. Acceptance criteria

- UPDATE/DELETE on `events` fails.
- Replay of `events` into an empty DB reproduces current-state tables (hash check).
- Migration tests: upgrade from every previous revision with fixture data.

## 10. Open questions

- Observer on SQLite vs DuckDB for live use: start with SQLite; switch if metric queries become slow.
