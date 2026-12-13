# Logging and Debugging

**Status:** Design

## 1. Purpose and scope

Operational logs (what the software did) as distinct from events (what happened in the simulation), diagnostics tools, and a troubleshooting guide for common problems.

## 2. Logs vs events

| | Events | Logs |
|---|---|---|
| About | the simulated world | the software |
| Audience | research, observer | developers, operators |
| Format | schema-validated JSON in DB | structured JSON lines |
| Retention | forever (dataset) | rotated |
| Examples | trade committed, vote cast | HTTP 500 from model server, slow checkpoint, reconnect attempt |

Software problems that affect the simulation produce **both** (e.g. a model outage logs the error and emits `model.endpoint_unavailable`).

## 3. Log format and levels

`structlog` → JSON lines to `logs/<service>-<date>.jsonl` and human-readable to console.
```jsonc
{"ts":"2026-12-20T09:15:02.113Z","level":"warning","service":"town","town_id":"town-a","simulation_id":"society-run-042",
 "tick":412,"component":"models.router","agent_id":"agent-town-a-014","msg":"retrying after timeout","attempt":2,"latency_ms":60012}
```
Levels: `debug` (off by default), `info` (lifecycle, connections), `warning` (retries, deferrals above threshold, lag), `error` (failed operations), `critical` (run cannot continue). Context (`town_id`, `simulation_id`, `tick`) bound automatically.

Rotation: daily or 100 MB, keep 14 files. Secrets redacted by a log processor.

## 4. Diagnostics tools

| Tool | Use |
|---|---|
| `GET /status`, `/health` | runtime, models, peers, disk |
| `python -m mas.diag town --config …` | checks config, DB integrity (`PRAGMA integrity_check`), event sequence continuity, checkpoint hashes |
| `python -m mas.diag replay --db … --until-tick N` | rebuild state to a tick for inspection |
| `python -m mas.diag agent --db … --agent ID --tick N` | shows the agent's observation, retrieved memories, response and outcome for a decision (prompt text only if stored) |
| `python -m mas.diag net --peer town-b` | connection test, signature check, round-trip time |
| `python -m mas.models check` | model latency, structured output test |
| Debug mode (`runtime.mode: debug`) | full prompts stored, step-one-tick control, prompt inspector in UI; marks run `debug` (excluded from datasets) |

## 5. Troubleshooting guide

| Symptom | Likely cause | Check / fix |
|---|---|---|
| Agents never act | model server unreachable; all decisions deferred | `/status` model health; `ollama ps`; endpoint in profile |
| Many `agent.decision_invalid` | model too small or schema too complex; context overflow | invalid-rate per model in System tab; shorten observation; raise `max_output_tokens`; try another model |
| Tick rate very low | GPU saturated; `lockstep` mode | queue length, GPU util; lower concurrency or agents; use `free_running` |
| Town stuck at round barrier | peer or controller unreachable | `mas.diag net`; firewall; `round_timeout` |
| Peer rejected | key mismatch or different `simulation_id` | compare public keys in config; same run started on all PCs? |
| Observer gaps | town observer outbox blocked | ingestion lag panel; town logs for observer stream errors |
| Different results on rerun (mock) | global RNG use, unordered iteration (sets/dicts) | lint rule; sort before iterating; seed streams |
| "database is locked" | long read transaction on writer connection | use read-only connections for API; check WAL mode |
| Electron shows "service not ready" | wrong Python path; port in use | app settings; log tail on error banner |

## 6. Profiling

`py-spy` for live profiling of a running town (`py-spy top --pid …`); timing metrics per tick phase (world, scheduling, resolution, checkpoint) exported in `/status` and logs every 100 ticks.

## 7. Implementation notes

`mas/logging.py` (structlog setup), `mas/diag/*.py`.

## 8. Acceptance criteria

- Every service writes structured logs with run context.
- Each troubleshooting row has been reproduced at least once during development and the check confirmed.

## 9. Open questions

- Central log collection to the observer PC (e.g. ship logs with events)? Proposed: collect log files at run end with artefacts; no live shipping.
