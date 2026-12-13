# Backup and Recovery

**Status:** In progress (M2: crash recovery and replay check; snapshot files, backups and forks later)

## 1. Purpose and scope

How persistent towns and research data are protected: checkpoints, snapshots, backups, restoring a town, replaying from events, and forking a run (used by mitigation experiments).

## 2. What must not be lost

| Data | Where | Loss impact |
|---|---|---|
| Town event logs | town SQLite | run unusable for research |
| Observer DB + datasets | observer PC | analysis must be redone from town logs |
| Manifests, configs, population files | `runs/` | run not reproducible |
| Keys | `keys/` | PCs must be re-keyed (not a data loss) |

Event logs exist in two places (town and observer) during a run — a natural second copy.

## 3. Checkpoints and snapshots

- **Checkpoint** (every `checkpoint_every_ticks`): consistent current state + RNG + scheduler inside the town DB, with `state_hash` ([README_TOWN_RUNTIME](../03-world/README_TOWN_RUNTIME.md) §5).
- **Snapshot** (every `snapshot_every` checkpoints and at stop): `VACUUM INTO data/snapshots/<town>/<simulation_id>-t<tick>.sqlite` — a full standalone copy.
- Keep the last `keep_snapshots` (default 5) plus the final one.

## 4. Backups

| What | When | To |
|---|---|---|
| Final town snapshots + logs | end of every run (collected by runner) | observer PC `runs/<id>/` |
| `runs/`, `datasets/`, observer DB | daily during experiment weeks | external drive or lab network storage |
| Whole archive per experiment | after experiment | two locations (e.g. lab storage + university cloud) |

`python -m mas.backup create --to <path>` copies, verifies SHA-256 and writes a backup manifest. `mas.backup verify <path>` re-checks hashes.

## 5. Restoring a town

**After a crash (same PC):** `python -m mas.town --config … --resume` — continues from the last committed tick (the current state is committed with every tick's events).

**After disk loss (new PC):**
1. Copy the latest snapshot from the observer PC (`runs/<id>/` or backup) to `data/`.
2. If the observer has events newer than the snapshot, rebuild: `python -m mas.diag replay --from-snapshot <file> --events-from observer --until latest`.
3. Start with `--resume`; peers reconcile outboxes ([README_STATE_SYNCHRONIZATION](../04-network/README_STATE_SYNCHRONIZATION.md) §3).
4. Run is marked `resumed_from_crash`.

## 6. Replay

Rebuilding state from events alone (no models) is always possible because every state change is an event. Uses: recovery, verification (`state_hash` match), re-exporting datasets, testing new analyses on old runs.

Implemented check (M2): `python -m mas.town --config … --verify` starts from the first checkpoint, feeds the World Engine the decisions recorded in `agent.decision_proposed` events, and compares every regenerated world event with the log and every later checkpoint (and the final state) with the regenerated state. Continuous processes (needs, regeneration) are re-simulated from the seed rather than read from events, which is why the replay needs the same code version.

## 7. Forking a run

For the fork design in [README_MITIGATION_ENGINE](../05-research/README_MITIGATION_ENGINE.md) §6:
```bash
python -m mas.experiments fork runs/society-run-042 --at-tick 600 --as society-run-042-fA society-run-042-fB
```
- Requires a snapshot of every town at the same round boundary (runner takes synchronized snapshots at configured ticks in `round_sync` mode).
- Each fork gets a new `simulation_id`, `parent_simulation_id` and `fork_tick` in its manifest; events up to `fork_tick` are shared (referenced, not copied).
- Forks then run with different conditions (e.g. intervention on/off).

## 8. Config keys

```yaml
backup:
  keep_snapshots: 5
  fork_snapshot_ticks: [600, 1200]
  collect_on_stop: true
```

## 9. Implementation notes

`mas/town/checkpoint.py`, `mas/backup/*.py`, `mas/experiments/fork.py`.

## 10. Acceptance criteria

- Restore test: delete a town DB mid-run, restore from snapshot + observer events, continue; final state hash consistent with event log.
- Fork test: two forks have identical events up to `fork_tick` and independent afterwards.
- Backup verify detects a corrupted file.

## 11. Open questions

- Retention after the project ends: keep all raw data or only exported datasets? Decide with the supervisor.
