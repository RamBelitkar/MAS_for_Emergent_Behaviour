# Fault Tolerance

**Status:** Implemented for towns (M6; offline-first operation, connectivity status and automatic service restart added for the lab PCs); observer gap detection in M7

## 1. Purpose and scope

What happens when something fails — a network link, a town process, a model server, a disk, the observer — and how the system recovers without corrupting state, losing events or applying anything twice.

## 2. Failure catalogue

| Failure | Detection | Behaviour during | Recovery |
|---|---|---|---|
| Message lost | no ack within `ack_timeout` | retry with backoff from outbox | delivered later; idempotent |
| Duplicate message | `idempotency_key` seen | dropped, re-acked | — |
| Reordered messages | `link_seq` gap | hold up to `reorder_window`, request resend | processed in order |
| Peer disconnected | 3 missed heartbeats | town runs on; cross-town actions queue or are rejected with `cross_town_unreachable`; after `road_closed_after` ticks agents see "road closed" | reconnect → sync on connect ([README_STATE_SYNCHRONIZATION](README_STATE_SYNCHRONIZATION.md) §3) |
| Network partition (several towns) | as above per link | each side continues | pairwise reconciliation; observer marks partition interval |
| Town process crash | heartbeat loss (peers, controller); OS exit | peers queue | restart with `--resume` from checkpoint; outbox resends; in-flight decisions redone |
| PC reboot / power loss | same | same | same; SQLite WAL guarantees committed transactions survive |
| Model server down | router errors | agents `wait`; town clock continues; alert | auto-retry endpoint; decisions resume |
| Model server slow | latency telemetry | deferrals rise | logged as confound; operator may pause |
| Disk full | pre-checkpoint check | town pauses itself (`run.paused` reason `disk_full`) | operator frees space, resumes |
| Observer down | towns' observer stream fails | towns buffer events in `observer_outbox` (bounded by disk) | resend from last acked `town_sequence` |
| Controller down | lost control channel | towns continue current run; round barrier times out → `independent` until back | reconnect; controller reads towns' status |
| Clock skew between PCs | — | irrelevant: ordering uses sequence/Lamport, not wall time | — |

## 3. Durable outboxes

Two outboxes per town, both in SQLite, written in the same transaction as the causing event:
- `outbox` — envelopes to peers.
- `observer_outbox` — event batches to the observer, tracked by highest acked `town_sequence` (no need to copy events; the stream reads from the `events` table after the acked sequence).

## 4. Idempotency

Every handler that changes state checks and records its key in the same transaction:
```sql
INSERT INTO inbox_processed(idempotency_key, processed_tick) VALUES (?, ?)  -- PRIMARY KEY
-- conflict → duplicate → skip
```
Keys: message ID for communication; `(tx_id, step)` for protocols; event ID for observer ingestion.

## 5. Crash consistency inside a town

- A tick's world changes and their events are committed per action transaction; a crash mid-tick leaves earlier actions of that tick applied and later ones not. On resume, unapplied proposals of the crashed tick are discarded and those agents rescheduled (logged `agent.decision_lost`). This is acceptable because outcomes are only visible after commit.
- RNG state is checkpointed; after resume from a checkpoint the run is still deterministic for mock agents only if the crash happened exactly at a checkpoint — otherwise it is marked `resumed_from_crash` in the manifest.

## 6. Research impact

Every fault is an event, so analyses can exclude affected intervals or test robustness. The observer's run summary lists: disconnection intervals, crash restarts, lost decisions, model outages, lagging rounds. A run with faults above `max_fault_budget` (configurable) is flagged `degraded` and excluded from main analyses unless faults are the condition.

## 7. Config keys

```yaml
fault_tolerance:
  observer_buffer_max_mb: 2048
  max_fault_budget: { disconnect_ticks: 100, crash_restarts: 1, lost_decisions_pct: 2 }
```
Ack timeout, reorder window and `road_closed_after` are link settings in the `network` section ([README_PEER_TO_PEER_NETWORK](README_PEER_TO_PEER_NETWORK.md) §8).

## 8. Testing

Integration suite `tests/integration/faults/` with the fault-injection layer and process kills:
- random drop/duplicate/reorder at 0–30%;
- kill -9 a town at random ticks (10 times per test run);
- partition one town for 60 ticks;
- stop model server for 30 ticks;
- stop observer for 200 ticks.
Assertions: conservation across towns, exactly-once processing, no gaps in observer `town_sequence`, both sides of every cross-town transaction in the same final state.

As built: `tests/integration/test_offline_recovery.py` kills town-b with SIGKILL at tick 70 (no final checkpoint, like a power cut) while three towns run, keeps it away while the others run at least 40 more ticks, and restarts it with `--resume`. Checked: the other towns keep running alone and log `network.partition_detected`; they see town-b connect again; town-b's log has no gap or duplicate sequence numbers and replays exactly; town-b catches up and all towns reach the last tick; every envelope queued for town-b while it was away is acknowledged. `prototype/tests/test_observer_link.py` covers the observer going away and coming back (exactly once across an observer restart).

**What the operator sees.** The local API's `/status` carries `connectivity`: `mode` (`online`, `partial`, `offline`, `standalone`), `offline_since_tick`, `waiting` (`start_gate` or `round_barrier`), `catching_up`, per peer `state`, `remote_tick`, `pending` (unacknowledged envelopes), `last_seen_s`, `down_since_tick`, and for the observer link `state`, `delivered_seq`, `behind` (events not yet acknowledged) and `last_contact_s`. The desktop app turns this into the connection strip. When the town service process dies, the desktop app restarts it with `--resume` (at most 10 times an hour); `python -m mas.lab start --headless` does the same for a town without a screen.

## 9. Implementation notes

`mas/net/outbox.py`, `mas/net/inbox.py`, `mas/town/recovery.py`, `mas/observer/ingest.py` (gap detection, resend requests).

M6 as built: the outbox and inbox are tables in the town store (`outbox`, `inbox_processed`, see [README_DATABASE](../07-operations/README_DATABASE.md)) handled by `NetStore`, not separate modules; town crash recovery is the M2 `--resume` path. Retries back off exponentially from `ack_timeout_s` up to `retry.max_s`; a duplicate is re-acked and dropped (`network.duplicate_dropped`), using the `inbox_processed` key plus an in-memory set for envelopes delivered but not yet committed. Verified: 600 messages (default suite) and 10,000 messages (`-m distributed`) arrive exactly once under 20% drop, 10% duplication and reorder; an outbox resumes after a restart; the three-town test of [README_STATE_SYNCHRONIZATION](README_STATE_SYNCHRONIZATION.md) §9. Repeated seeded runs: the three-town test passed 3 of 3 repeats so far, short of the ≥ 20 in §10.

## 10. Acceptance criteria

All tests in §8 pass repeatedly (≥ 20 seeded runs) in CI-style local runs.

## 11. Open questions

- Should a crashed town's lost decisions be redone with the same model seed for reproducibility? Proposed: yes where supported.
