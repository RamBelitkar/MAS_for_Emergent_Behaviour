# Observer System

**Status:** Design

## 1. Purpose and scope

The observer is the research instrument: a separate process (normally on its own PC) that receives copies of every event from every town, stores them, reconstructs the global history, and runs metrics, detectors and analysis. It is **passive** in baseline conditions: nothing it computes reaches the towns.

## 2. Architecture

```text
 Town A ─┐  signed event batches (WS/TLS, push)
 Town B ─┼─► Ingestion ─► Observer event store (SQLite/DuckDB) ─► Graph builder
 Town C ─┘      │                    │                               │
                │ gap detection      ▼                               ▼
                │                Metrics engine (windowed) ──► Emergence engine ──► Alerts
                │                    │                               │
                ▼                    ▼                               ▼
          Run registry        Behaviour analysis            Prediction engine
                                                                    │
                                              (only if condition enables) Mitigation engine ─► control channel
                                                                    │
                                Observer API (HTTP/WS, read-only) ──► Electron global dashboard
```

## 3. Ingestion

- Each town pushes batches `{town_id, from_sequence, to_sequence, events[], signature}`.
- Observer verifies signature, validates each event against its schema, checks continuity of `town_sequence`; on a gap, requests resend from the town (towns keep all events, so nothing is lost).
- Idempotent by `event_id`.
- Acks highest contiguous sequence; the town advances its `observer_outbox` pointer.
- Ingestion lag (event tick vs observer receive time) is tracked and shown.

## 4. Passivity guarantee

- The ingestion port accepts only event batches and returns only acks/resend requests.
- Analysis outputs (`observer.pattern_detected`, metrics) are stored only in the observer DB.
- The mitigation engine is the only component allowed to send anything to towns, via the separate controller channel, and only when the run's manifest has `mitigation.enabled: true`. The towns reject `mitigation.*` commands if their own config does not enable it (double check).
- A test captures all traffic from the observer host to towns in a baseline run and asserts that only acks/resend requests flow.

## 5. Global ordering

Events are stored with `(lamport, source_town_id, town_sequence)` as the global order key. Views:
- **per-town timeline** — by `town_sequence`;
- **global causal timeline** — by Lamport order;
- **simulation-time view** — by `(round, simulation_tick)`, for metrics per window.

## 6. Storage

- `observer.sqlite` (events, runs, agents registry, derived tables) for live use.
- At run end, export to Parquet partitioned by `simulation_id/town_id/event_type` for analysis ([README_DATA_COLLECTION](README_DATA_COLLECTION.md)). DuckDB queries Parquet directly for large analyses.

## 7. Derived state

The observer maintains materialised views updated as events arrive: agent registry (identity, town, traits, model), inventories/wealth (reconstructed from economy events), relationship graphs per window, institutions and memberships, rule sets, beliefs/opinions per topic (from `agent.belief_updated`), message graph.

Reconstructed state is cross-checked against towns' `town.checkpoint_saved` state hashes for the parts both have (wealth, memberships). A mismatch is an ingestion bug and raises an alert.

## 8. Live and offline modes

- **Live**: metrics every `metrics_window_ticks`, detectors on each new window, dashboard updates.
- **Offline**: same code over exported Parquet, for re-analysis with new metric versions. Results tagged with `analysis_version`.

## 9. Observer API

Read-only: `/runs`, `/runs/{id}/towns`, `/events?…`, `/metrics?name=&window=`, `/graphs/{kind}?tick=`, `/patterns`, `WS /stream`. Used by the global dashboard ([README_GLOBAL_DASHBOARD](../06-desktop/README_GLOBAL_DASHBOARD.md)).

## 10. Config keys

```yaml
observer:
  listen: { host: 0.0.0.0, port: 8301 }
  api: { host: 127.0.0.1, port: 8302 }
  storage: { path: data/observer.sqlite, export_dir: datasets/ }
  metrics_window_ticks: 50
  metrics_step_ticks: 10
  verify_state_hashes: true
  analysis_version: 1
```

## 11. Implementation notes

`mas/observer/` — `ingest.py`, `store.py`, `views/*.py`, `graphs.py`, `metrics/`, `emergence/`, `behaviour/`, `prediction/`, `mitigation/`, `api.py`, `main.py`.

## 12. Acceptance criteria

- No event lost or duplicated across observer restarts and town crashes.
- Reconstructed wealth equals towns' checkpoint state at every checkpoint.
- Baseline traffic test passes (§4).

## 13. Open questions

- One observer per society or one per town with a central merge? One per society is simpler; revisit if event volume is too high (estimate: 20 agents × 3 towns × ~10 events/decision).
