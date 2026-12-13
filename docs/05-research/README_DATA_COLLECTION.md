# Data Collection

**Status:** Implemented (M8: export in `prototype/observer/export.py`, `python -m mas.datasets verify|card`; §9)

## 1. Purpose and scope

What data is collected, where, at what detail, how it is exported into research datasets, and what is deliberately **not** collected.

## 2. Sources

| Source | Content | Stored in |
|---|---|---|
| Town event log | all events ([README_EVENT_PROTOCOL](../04-network/README_EVENT_PROTOCOL.md)) | town SQLite → observer |
| Town current state | checkpoints | town SQLite / snapshots |
| Model telemetry | `model.call_completed` (tokens, latency, errors) | events (observer visibility) |
| System telemetry | CPU/GPU/RAM use per PC, every 30 s | `system_metrics` table on each PC → observer |
| Observer derived data | metrics, graphs, pattern reports, predictions | observer DB |
| Manifests | configs, seeds, model digests, commit | `runs/<id>/` |
| Prompts | template versions always; full prompts only in debug runs | events / `prompts` table |

## 3. Detail levels

| Setting | Default | Notes |
|---|---|---|
| `events.log_observations` | `summary` | `full` stores whole observation packets (large; useful for counterfactual analysis) |
| `events.store_prompts` | `false` | `true` only for debugging; marks run `debug` |
| `memory.log_retrievals` | `false` | IDs of memories retrieved per decision |
| `system_metrics.interval_s` | 30 | |

## 4. Not collected

- **No chain-of-thought.** Only `intent_summary` (≤ 200 chars), plans, beliefs and actions. If a model emits reasoning text, it is discarded by the adapter.
- No personal data of operators or real people.
- No API keys or secrets.

## 5. Dataset export

At the end of each run (and on demand), the observer exports:
```text
datasets/<experiment_id>/<condition_id>/<simulation_id>/
  manifest.json
  resolved_config.yaml
  population_<town>.json
  events/<town_id>/<event_type>.parquet
  tables/agents.parquet          # identity, traits, model, role
  tables/messages.parquet
  tables/trades.parquet
  tables/beliefs.parquet
  tables/institutions.parquet
  tables/votes.parquet
  metrics.parquet
  patterns.parquet
  predictions.parquet
  model_calls.parquet
  system_metrics.parquet
  run_health.json                # faults, lag, invalid output rate, degraded flag
```
CSV copies of the small tables for convenience. Column names and types are defined by the pydantic models; a JSON Schema per table is written to `datasets/schema/`.

## 6. Dataset card

Each experiment dataset gets `DATASET_CARD.md`: purpose, hypotheses, conditions, number of runs, models and digests, software version, known issues (degraded runs), field descriptions, licence, how to cite, and a note that agent texts are model-generated and may contain errors or biases.

## 7. Volume estimate

Per decision ≈ 6–10 events (~1–3 KB each). 20 agents × 3 towns × 1500 ticks / 6-tick interval ≈ 15 000 decisions ≈ 150 000 events ≈ 300 MB raw JSON per run, ~40 MB as Parquet. A 6-experiment programme of ~150 runs ≈ 6 GB Parquet. Fits on the observer PC; backups in [README_BACKUP_AND_RECOVERY](../07-operations/README_BACKUP_AND_RECOVERY.md).

## 8. Integrity

- Export includes SHA-256 per file in `manifest.json`.
- Events keep their signatures; `python -m mas.datasets verify <dir>` checks signatures and hashes.

## 9. Implementation notes

Planned: `mas/experiments/export.py` (pyarrow), `mas/datasets/verify.py`, `mas/datasets/card.py` (template).

As built (M8): the export lives with the observer, which owns the event store — `prototype/observer/export.py`,
run from `prototype/` as `python -m observer export --db <observer.sqlite> --out <dir> [--manifest ...]` (the
experiment runner calls it after every run). It first recomputes every observer output from the stored events
(the same code as live, in the global order round → tick → Lamport → town → sequence), then writes the layout of §5:

- `events/<town>/<event_type>.parquet`: envelope columns (`simulation_id, town_id, town_sequence, event_id, lamport,
  tick, round, event_type, actor_kind, actor_id, subject_kind, subject_id, correlation_id, experiment_id,
  condition_id, repeat`), the payload as JSON and the **whole envelope as JSON**, so the dataset alone rebuilds an
  observer store (`python -m observer import <dir> --db new.sqlite` prints whether the recomputed metrics are identical);
- `tables/`: `agents` (identity + `trait_*` from `population_<town>.json`), `messages`, `trades` (with `parties`),
  `beliefs`, `institutions`, `votes`, `model_calls`, `interventions`: payload fields as columns, nested values as JSON text;
- `metrics.parquet` (one row per window and scope), `patterns.parquet`, `predictions.parquet` (predictions, their
  scoring, attributions), `recommendations.parquet`; `system_metrics.parquet` is empty (host metrics not collected yet);
- `csv/` copies of the tables and observer outputs; `datasets/schema/<table>.schema.json` from the Parquet schemas;
- `run_health.json`: per town events received vs the town's last sequence (missing), gaps, batches; invalid-output
  rate; lost decisions; network fault events; runner problems; `degraded` with reasons;
- `manifest.json`: the run manifest (README_REPRODUCIBILITY §3), observer settings (detector version, predictor model,
  windows, thresholds), counts and the SHA-256 of every other file.

`mas/datasets/verify.py` re-hashes every listed file, reports missing, modified and unlisted files, and checks that
each event file holds only its own simulation, town and type with unique sequences. `mas/datasets/card.py` writes
`DATASET_CARD.md` (§6) from `experiment.yaml` and the run manifests. Events carry no per-event signature: towns sign
each batch on the observer link and the observer verifies it on receipt (README_OBSERVER_SYSTEM §4); the card says so.
Both acceptance criteria are tests (`prototype/tests/test_observer_export.py`).

## 10. Acceptance criteria

- Exported events re-import into an empty observer and reproduce the same metrics.
- `verify` detects a modified file.

## 11. Open questions

- Publish datasets publicly after the project? Requires review of generated texts for harmful content; decide before the final report.
