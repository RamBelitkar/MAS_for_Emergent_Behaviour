# Reproducibility

**Status:** Implemented (M8: manifests, `rerun --verify-exact`, manifest validation; §9)

## 1. Purpose and scope

What is recorded so any run can be repeated, what "reproducible" can and cannot mean with LLMs on GPUs across several PCs, and how runs are re-executed and compared. Extends §9 of [README_ARCHITECTURE_ELECTRON](../01-project/README_ARCHITECTURE_ELECTRON.md).

## 2. Levels of reproducibility

| Level | Meaning | Achievable for |
|---|---|---|
| **Exact** | identical event logs | mock agents, same code, same seed (single town; multi-town in `lockstep_global` mode) |
| **Configuration** | same inputs (configs, population, prompts, model digests, code); outputs may differ | all LLM runs |
| **Statistical** | repeats under the same configuration give the same distribution of outcomes within CIs | the goal for research claims |

Research claims rely on **statistical** reproducibility with **configuration** reproducibility guaranteed.

## 3. Run manifest

`runs/<simulation_id>/manifest.json`:
```jsonc
{
  "simulation_id": "society-run-042",
  "experiment": { "id": "exp-model-mix", "condition": "mixed", "repeat": 3 },
  "created_at": "2026-12-20T09:12:00Z",
  "code": { "commit": "8778b96…", "dirty": false, "package_version": "0.3.0" },
  "config": { "resolved_hash": "sha256:…", "files": { "simulation": "sha256:…", "towns/town-a": "sha256:…" } },
  "population": { "town-a": "sha256:…" },
  "seeds": { "run": 1003, "derived": "hash(run, town, agent, purpose)" },
  "prompts": { "decision": "v4", "reflection": "v2", "personality": "v1" },
  "models": [{ "profile": "qwen3-8b", "provider": "ollama", "model": "qwen3:8b", "thinking": "off",
               "digest": "sha256:…", "server_version": "0.5.x", "temperature": 0.7, "seed_supported": true }],
  "hardware": { "town-a": { "gpu": "RTX 4070 12GB", "driver": "…", "host": "lab-pc-1" } },
  "python": "3.11.9", "packages_lock_hash": "sha256:…",
  "distributed": { "time_mode": "round_sync", "topology": "full_mesh" },
  "flags": { "tainted": false, "debug": false, "resumed_from_crash": false, "degraded": false }
}
```
`dirty: true` (uncommitted changes) is refused for registered experiments.

## 4. Seeds

All randomness derives from the run seed: `seed(run, town_id, agent_id, purpose[, tick])` via a hash (`mas/rng.py`), giving independent streams for world, weather, scheduler, population generation, resolution order, mock agents, model calls (when the provider accepts a seed). No code uses global random state (lint rule against `random.random()` / `np.random.*` module functions). Per-tick processes derive a fresh stream per tick, so no generator state needs saving and a resumed run draws exactly what an uninterrupted one would (tested by killing a town with `kill -9` and comparing). Event, proposal, order and other IDs are ULIDs built from such streams and a simulated timestamp, so they too are identical across runs with the same seed.

## 5. Sources of non-determinism (and handling)

| Source | Handling |
|---|---|
| LLM sampling | seed passed when supported (derived from run seed, town, agent, purpose and tick); temperature recorded; repeats. With a deterministic model (the mock provider) and `lockstep`, two runs with the same seed give identical logs apart from latency fields (tested) |
| GPU numeric non-determinism, batching | cannot remove; repeats; same hardware class per experiment |
| Model call timing → which tick a proposal lands | record `decision_started_tick` and `submitted_tick`; `lockstep` mode option. Replay uses the logged observations and proposals, so world replay is exact in both clock modes |
| Network timing between towns | `round_sync`; record delivery ticks |
| Model updates | pin digests; runner checks digests before start |
| Library versions | lock file (`uv.lock` / `requirements.lock`) hash in manifest |

## 6. Re-running

```bash
python -m mas.experiments rerun runs/society-run-042/manifest.json            # same config & seeds
python -m mas.experiments rerun ... --verify-exact                            # mock runs: compare event logs
python -m mas.experiments compare runs/society-run-042 runs/society-run-117   # metric comparison
```
`rerun` refuses if code commit or model digests differ, unless `--allow-drift` (recorded).

## 7. Replay

The event log of a run can be replayed into an empty town database (no models needed) to rebuild state, regenerate exports or test new analyses. Replay verifies checkpoint hashes along the way.

## 8. Archive

For each experiment: manifests, resolved configs, population files, event logs (Parquet), observer DB, code commit — archived together ([README_BACKUP_AND_RECOVERY](README_BACKUP_AND_RECOVERY.md)). Model weights are not archived (too large); digests identify them.

## 9. Acceptance criteria

- Mock run rerun with `--verify-exact` matches.
- LLM run rerun starts with identical resolved config hash and population hash.
- Manifest validation fails for dirty code in a registered experiment.

As built (M8): `mas/experiments/manifest.py` writes the manifest of §3 (plus `manifest_version`, `max_ticks`,
`config.town_hashes`, the experiment's run order, configs root and file, and the runner's Python executable). Hardware
is the runner machine (`nvidia-smi` GPU name, memory and driver when present); `packages_lock_hash` hashes the
installed distributions and versions (there is no lock file yet). `python -m mas.experiments manifest-check <file>
[--registered]` validates one; `run --registered` refuses dirty code, an unknown commit and unpinned model digests.
Towns start every new run with `run.started` (manifest hash, config hash, code commit) and write the experiment
reference into every envelope (`--experiment`, `--manifest` on `python -m mas.town`).

`rerun` re-resolves the condition, refuses a different resolved config hash (and a different code commit unless
`--allow-drift`, which is recorded), runs the towns and an observer again in `runs/<sim>/rerun/`, and with
`--verify-exact` compares every town's event log without wall-clock fields. Exact equality is expected — and
enforced — only for isolated towns (topology `none`) or `lockstep_global`; for connected free-running towns the
difference is reported, not failed. Verified: the M8 pilot's isolated run `society-run-1000-dev-smoke-isolated`
re-runs with identical logs in all three towns; the acceptance test `tests/integration/test_experiment_harness.py`
does the same (marker `distributed`). The LLM criterion needs the live model gate (M3) and is not verified yet.

## 10. Open questions

- Should model weights for the exact digests be kept on a lab drive for long-term reproducibility? Recommended if storage allows (~5–10 GB per model).
