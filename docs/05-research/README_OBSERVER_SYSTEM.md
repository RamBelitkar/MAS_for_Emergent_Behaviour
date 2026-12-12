# Observer System

**Status:** Implemented as the prototype observer station (`prototype/observer/`: link, store, metrics, detectors, prediction, dashboard; M8: Parquet export and re-import, predictor training, checkpoint-hash cross-check, mitigation channel off by default)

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

- The town **dials out** to the observer (`python -m mas.town … --observer ws://HOST:8301 --observer-key ed25519:file:keys/observer.pub`, or `network.observer` in the town config). All frames are JSON; signatures are Ed25519 over canonical JSON of every other field:

  ```text
  observer → town   {kind: challenge, nonce}
  town → observer   {kind: hello, town_id, simulation_id, protocol: 1, nonce, challenge, signature}
  observer → town   {kind: welcome, town_id, simulation_id, nonce: <town's challenge>, last_seq, signature}
  town → observer   {kind: batch, town_id, simulation_id, from_seq, to_seq, events[], signature}
  observer → town   {kind: ack, seq} | {kind: resend, from_seq}
  ```

  The observer only accepts towns on its allow-list (`towns[].public_key`); the town only accepts a welcome signed by the configured observer key. `last_seq` in the welcome is the resume point, so the town needs no outbox for the observer: it re-reads its own event log. At most 4 batches are in flight ahead of the acks.
- Each town pushes batches `{town_id, from_sequence, to_sequence, events[], signature}`.
- Observer verifies signature, validates each event against its schema, checks continuity of `town_sequence`; on a gap, requests resend from the town (towns keep all events, so nothing is lost).
- Idempotent by `(simulation_id, town_id, town_sequence)` (`INSERT OR IGNORE`); a malformed event is never stored, and the batch is re-requested from it.
- Acks highest contiguous sequence; the town advances its `observer_outbox` pointer.
- Ingestion lag (event tick vs observer receive time) is tracked and shown.

## 4. Passivity guarantee

- The ingestion port accepts only event batches and returns only acks/resend requests.
- Analysis outputs (`observer.pattern_detected`, metrics) are stored only in the observer DB.
- The mitigation engine is the only component allowed to send anything to towns, via the separate controller channel, and only when the run's manifest has `mitigation.enabled: true`. The towns reject `mitigation.*` commands if their own config does not enable it (double check).
- A test captures all traffic from the observer host to towns in a baseline run and asserts that only acks/resend requests flow. Implemented in `prototype/tests/test_observer_link.py`, which records every frame the observer sends: only `challenge`, `welcome`, `ack` and `resend` occur.
- In M7 the observer writes recommendations (`kind: recommendation`, `applied: false`, reason "passive observation: mitigation OFF") but has no channel to send them.
- M8: the controller channel is the town's own authenticated link. Only when the observer config has `mitigation.enabled: true` does the observer send signed `intervention` frames on it ([README_MITIGATION_ENGINE](README_MITIGATION_ENGINE.md) §8); otherwise the dispatcher is never attached, and `prototype/tests/test_observer_mitigation.py` checks that no such frame is sent. Towns apply an intervention only if their config allows its type.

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

The towns also emit `town.state_sampled` (visibility `observer`) every `--sample-every` ticks (default 10) while an observer link is attached: per-agent status, location, health, energy, needs and inventory, node levels, institutions, last prices and the count of rules in force; the first sample of each process also carries the map (locations, roads, display name). Samples are runtime events, ignored by replay. They let the observer draw towns and compute stock-based metrics without replaying the world engine.

Reconstructed state is cross-checked against towns' `town.checkpoint_saved` state hashes for the parts both have (wealth, memberships). A mismatch is an ingestion bug and raises an alert.

## 8. Live and offline modes

- **Live**: metrics every `metrics_window_ticks`, detectors on each new window, dashboard updates.
- **Offline**: same code over exported Parquet, for re-analysis with new metric versions. Results tagged with `analysis_version`.

## 9. Observer API

Read-only, 127.0.0.1 only. As built (M7):

| Endpoint | Returns |
|---|---|
| `GET /api/runs` | runs with event counts |
| `GET /api/runs/{sim}/summary` | per-town summary, prediction scores, current risks, monitor cost, link status |
| `GET /api/runs/{sim}/towns/{town}` | the observer's copy of a town (map, agents, nodes, institutions) |
| `GET /api/runs/{sim}/events?town=&types=&agent=&after_lamport=&limit=` | stored events |
| `GET /api/runs/{sim}/outputs/{kind}?after_id=` | `metrics`, `pattern`, `prediction`, `prediction_scored`, `attribution`, `recommendation` |
| `GET /api/runs/{sim}/graph?window=` | interaction graph across towns |
| `WS /api/stream` | outputs as they are written |

Used by the global dashboard ([README_GLOBAL_DASHBOARD](../06-desktop/README_GLOBAL_DASHBOARD.md)), which the API also serves at `/`.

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

Added in M8 (`prototype/configs/observer.yaml`): `prediction_model: <path>` (a trained model JSON; default is the built-in `logit-1`), `mitigation: { enabled: false, policy: [...] }` (off by default; a policy without `enabled: true` is rejected; cooldown and per-run limits are set per policy rule; only used in live mode), and the belief detector thresholds under `thresholds:` (`conformity_min_agents`, `conformity_social_share`, `conformity_agree_rise`, `polar_min_camp`, `polar_middle_max`, `polar_cross_ties_max`).

## 11. Implementation notes

Planned: `mas/observer/` — `ingest.py`, `store.py`, `views/*.py`, `graphs.py`, `metrics/`, `emergence/`, `behaviour/`, `prediction/`, `mitigation/`, `api.py`, `main.py`.

As built in M7 the observer lives in **`prototype/observer/`** (the project's monitoring testbed folder, by the user's decision; the first single-world prototype moved to `prototype/legacy/`). It imports only `mas.contracts` and carries its own copy of the signing code (`crypto.py`, kept byte-identical to `mas.net.signing` by a test). Town side: `mas/town/observer_link.py` and `mas/town/sample.py`.

| Module | Role |
|---|---|
| `config.py` | `ObserverConfig` from `prototype/configs/observer.yaml` |
| `ingest.py`, `store.py` | link handshake, validation, gap/resend, idempotent SQLite store |
| `society.py` | derived state from events and samples (agents, interactions, towns) |
| `metrics.py` | windowed metrics ([README_EMERGENCE_METRICS](README_EMERGENCE_METRICS.md)) |
| `detectors.py` | pattern candidates ([README_EMERGENCE_ENGINE](README_EMERGENCE_ENGINE.md)) |
| `predictor.py` | early warnings, scoring, attribution ([README_PREDICTION_ENGINE](README_PREDICTION_ENGINE.md)) |
| `monitor.py` | observe → detect → predict → attribute → recommend, per town and for the society |
| `api.py`, `__main__.py` | read-only API and `python -m observer` |
| `export.py` | M8: dataset export and re-import (`python -m observer export`, `python -m observer import`) |
| `train.py` | M8: predictor training and run-grouped evaluation (`python -m observer train`) |
| `mitigation.py` | M8: intervention policy (off by default) |

Checkpoint-hash cross-check (M8): after each experiment run the runner compares every checkpoint a town stored
(`town.checkpoint_saved` id and state hash in the town's SQLite) with the observer's exported copy of the event;
a missing or different hash marks the run degraded (`runs/<sim>/health.json`, key `checkpoints`). The M8 pilot:
90 checkpoints compared, 0 mismatched, 0 missing.

Run: `cd prototype && python -m observer` (dashboard on http://127.0.0.1:8302), or the Electron shell in `prototype/electron/`. See [prototype/README.md](../../prototype/README.md).

## 12. Acceptance criteria

- No event lost or duplicated across observer restarts and town crashes.
- Reconstructed wealth equals towns' checkpoint state at every checkpoint.
- Baseline traffic test passes (§4).

M7 status: lossless, duplicate-free ingestion across an observer restart, refusal of unknown town keys and of a wrong observer key, and the traffic test are covered by `prototype/tests/test_observer_link.py`. In a live run, three towns over 1,500 ticks gave 48,729 events at the observer with 0 gaps; the observer was restarted mid-run and the towns resumed from `last_seq`. The checkpoint-hash cross-check is not implemented yet.

## 13. Open questions

- One observer per society or one per town with a central merge? One per society is simpler; revisit if event volume is too high (estimate: 20 agents × 3 towns × ~10 events/decision).
