# Town Runtime

**Status:** Implemented (M2 headless runtime, checkpoints, recovery, replay; M3 LLM agents; M5 local API and watchdog; M6 network)

## 1. Purpose and scope

The Town Runtime is the process that runs one town on one PC: it owns the clock, the tick loop, start/pause/resume/stop, checkpoints and recovery, and it wires together the World Engine, Agent Runtime, storage, network node and local API. It keeps running whether or not anyone is looking at the UI.

## 2. Process

```bash
python -m mas.town --config configs/towns/town-a.yaml            # headless
python -m mas.town --config ... --resume                          # continue after a stop or crash
python -m mas.town --config ... --verify                          # replay the stored run and compare
#   --db PATH (default town.storage.path)  --max-ticks N  --tick-ms MS  --run-id ID  --set key=value
#   --network (peer links and observer from the config; offline-first, see README_DISTRIBUTED_ARCHITECTURE §3)
#   --experiment EXP:COND:REPEAT  --manifest FILE   (M8: tag every event with the experiment ref and
#     emit run.started with manifest/config hashes; normally passed by `python -m mas.experiments run`)
```
Electron starts the same command as a child process and connects to its local API ([README_ELECTRON_APP](../06-desktop/README_ELECTRON_APP.md)). If Electron quits, the runtime keeps going unless it was started with `--exit-with-parent`.

## 3. Run states

```text
 created ──start──► running ──pause──► paused ──resume──► running
                      │                   │
                      └──────stop─────────┴──► stopping ──► stopped
                      │
                      └──fatal error──► failed (last checkpoint kept)
```
- **pause**: clock stops; in-flight model calls finish and their proposals are held until resume.
- **stop**: finish in-flight calls (or cancel after `stop_timeout_s`), resolve held proposals, write a final checkpoint, flush outbox, emit `town.stopped`.
- Commands come from the local API (operator), from the experiment runner, or from a distributed run controller ([README_DISTRIBUTED_ARCHITECTURE](../04-network/README_DISTRIBUTED_ARCHITECTURE.md)).

## 4. Tick loop

```python
while state == RUNNING and tick < max_ticks:
    await sync.wait_for_round_permission(tick)     # only in round-synchronised multi-town runs
    tick += 1
    world.advance(tick)                            # deterministic processes, seeded
    net.deliver_incoming(tick)                     # validated by world engine
    agents.schedule_and_start(tick)                # async model calls
    proposals = agents.collect_ready(tick)
    world.resolve(proposals, tick)                 # seeded random order, atomic
    if lockstep: await agents.wait_all_started_in(tick)
    if tick % checkpoint_every == 0: checkpoint()
    await pace(tick)                               # optional wall-clock pacing
```

**Pacing.** `clock.tick_ms` sets a minimum wall-clock duration per tick (0 = as fast as possible). In `free_running` mode slow model calls do not hold the clock; in `lockstep` mode they do ([README_AGENT_RUNTIME](../02-agents/README_AGENT_RUNTIME.md) §5).

## 5. Checkpoints and recovery

- **Every tick** commits its events and the new current state (world + scheduler, one JSON snapshot with its hash) in **one** SQLite transaction. The log and the state can never be out of step; a crash loses at most the tick in progress.
- A **checkpoint** (every `checkpoint_every_ticks`, at tick 0 and at stop) additionally keeps that snapshot, with `town.checkpoint_saved` recording its state hash. Checkpoints are the starting points for replay checks, restores and forks.
- **Recovery** (`--resume`): load the current snapshot, check that its `town_sequence` equals the end of the event log and that its hash matches, then continue with the next tick. No RNG state needs restoring: every draw comes from a stream derived from `(seed, town, purpose, tick)`. Resuming refuses a changed config hash. Agents whose model calls were in flight are re-queued (LLM agents, M3).
- A resumed run emits a second `town.started` with `resumed_from` = latest checkpoint.

See [README_BACKUP_AND_RECOVERY](../07-operations/README_BACKUP_AND_RECOVERY.md).

## 6. Local API

FastAPI bound to `127.0.0.1` only.

| Endpoint | Purpose |
|---|---|
| `GET /status` | run state, tick, agent counts, model health, peers |
| `POST /control/{start|pause|resume|stop}` | operator commands (logged as `run.*` with actor `operator`) |
| `GET /agents`, `GET /agents/{id}` | current state for the UI |
| `GET /world` | map, resources, institutions |
| `GET /events?after_seq=&types=` | paginated event log |
| `WS /stream` | live events + periodic state deltas |
| `GET /metrics/local` | simple town metrics for the town dashboard |
| `GET /metrics/interactions` | interaction rate per half-day window and per resident ([README_TOWN_DASHBOARD](../06-desktop/README_TOWN_DASHBOARD.md) §3.1) |

Operator commands that would change world state (e.g. give resources) do not exist in research mode. A `debug` mode allows them, marks the run `tainted: true`, and the observer excludes tainted runs from datasets.

## 7. Health and watchdog

- A watchdog task checks that the tick loop advanced within `watchdog_s`; otherwise logs `town.stalled` with the stack of pending tasks.
- Model endpoint health is polled every 30 s; status in `/status`.
- Disk space check before each checkpoint.

## 8. Config keys

```yaml
clock: { mode: free_running, tick_ms: 500 }
simulation: { max_ticks: 2000, checkpoint_every_ticks: 50 }
runtime:
  stop_timeout_s: 120
  watchdog_s: 60
  snapshot_every: 10
  exit_with_parent: false
  mode: research                 # research | debug
```

## 9. Events

`town.started`, `town.stopped`, `run.paused`, `run.resumed`, `town.checkpoint_saved`, `town.tick_advanced`, `town.stalled`, `town.error_logged`.

## 10. Implementation notes

M2: `mas/town/runtime.py` (`TownRuntime`: `create`/`open`, `step`, `run`, `pause`/`resume`/`request_stop`/`stop`, `EventWriter` giving envelopes their sequence, Lamport time and a deterministic `event_id`), `mas/town/replay.py` (replay check), `mas/town/__main__.py` (CLI). The local API (`api.py`), watchdog and health checks arrive with the desktop app (M5). Wall-clock time appears only in `occurred_at` and in latency fields.

M3: with `agent_kind: llm` a tick is `_begin` (advance, schedule, observe, start cycles) → `astep` waits (`lockstep`: for every cycle started; `free_running`: one event-loop turn) → `_finish` (collect finished cycles, resolve, wake, commit). `step()` stays synchronous for mock agents only. The snapshot gains an `agents` part (minds, in-flight start ticks, profile backoff); changed memories are written in the same transaction. `run()` logs `model.profile_described` before the first tick and `astop()` cancels decisions in flight (logged as lost). Replay consumes observations at the tick of their `agent.observation_received` event, so decisions submitted ticks later (free-running) still replay exactly. `python -m mas.town --report` summarises decisions, invalid outputs, model latency/tokens per profile and memory activity from the log.

M5: `mas/town/service.py` (`TownService`: run control, subscribers, watchdog logging `town.stalled`, `--exit-with-parent`), `mas/town/api.py` (FastAPI app: `/status`, `/health`, `POST /control/{start|pause|resume|stop}`, `/agents`, `/agents/{id}`, `/world`, `/events?after_seq&types&limit`, `/metrics/local`, `WS /stream`), `mas/town/views.py` (read-only projections; secret ballots show only the tally). The API binds 127.0.0.1, rejects other hosts (403) and requests without the bearer token (401; the stream takes `?token=` and closes with 4401). All handlers are `async` so they run on the event loop that owns the SQLite connection. `python -m mas.town --serve [--api-port] [--autostart] [--exit-when-stopped]`; uvicorn's signal capture is disabled and SIGINT/SIGTERM stop the run cleanly.

M6: `--network` attaches a `NetNode`. In `_begin`, after the clock advances, envelopes due at this tick are handed to the World Engine (`engine.receive`), and link changes are applied (`engine.set_link`). In the commit, the engine's `outbound` items become signed outbox rows and processed inbound keys become `inbox_processed` rows in the **same transaction** as the tick's events; only then does the node send them and ack the inbound ones. With `sync.mode: round_sync` the town waits at the end of each round for connected peers (`sync.round_lagging` after the timeout); `lockstep_global` needs the run controller (M8) and is refused at start. `python -m mas.dev up --towns 3` starts a local three-town society for development.

## 11. Acceptance criteria

- Kill -9 during a run; restart with `--resume`; the run continues from the last checkpoint with no duplicate or missing `town_sequence` numbers.
- Pause holds the clock; no world events are produced while paused.
- Headless run of 1000 ticks with mock agents completes without the UI.

## 12. Open questions

- Should a town keep simulating while it is disconnected from a round-synchronised run, or wait? Default: wait up to `round_timeout`, then continue and mark rounds as `desynced` (see distributed docs).
