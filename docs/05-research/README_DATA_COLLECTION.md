# Data Collection

**Status:** Design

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

`mas/experiments/export.py` (pyarrow), `mas/datasets/verify.py`, `mas/datasets/card.py` (template).

## 10. Acceptance criteria

- Exported events re-import into an empty observer and reproduce the same metrics.
- `verify` detects a modified file.

## 11. Open questions

- Publish datasets publicly after the project? Requires review of generated texts for harmful content; decide before the final report.
