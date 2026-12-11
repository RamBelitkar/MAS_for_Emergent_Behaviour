# Distributed Architecture

**Status:** In progress (M6: towns as separate processes linked peer to peer, `round_sync` barrier, topologies; run controller in M8)

## 1. Purpose and scope

How the society runs across several PCs: one town per PC, an observer PC, and how runs are started, kept in step and stopped across machines. Details of transport, sync, security and faults are in the other network documents.

## 2. Execution model

```text
           ┌──────────── run controller (on observer PC) ────────────┐
           │  start / pause / stop / round barrier (optional)        │
           ▼                    ▼                     ▼              │
     Town A (PC1)  ◄──P2P──► Town B (PC2) ◄──P2P──► Town C (PC3)     │
           │                    │                     │              │
           └────────── one-way event streams ─────────┴──► Observer ─┘
```

- **Towns are authoritative and independent.** Each runs its own clock and can run alone.
- **P2P links** carry only cross-town protocol traffic: messages, trade/migration transactions, public news, heartbeats.
- **Observer** receives event copies. It sends nothing to towns in baseline runs.
- **Run controller** (part of the experiment runner on the observer PC) sends lifecycle commands and, in synchronised mode, round barriers. Control traffic is separate from the observation stream and carries no observation data, so it cannot leak analysis results to agents.

## 3. Time across towns

| Mode | How | Use |
|---|---|---|
| `independent` | each town ticks at its own pace | demos, robustness tests |
| `round_sync` (default for experiments) | towns run freely within a round (`ticks_per_round`), then wait at a barrier until all towns report `round_done` or `round_timeout` passes | comparable progress across PCs with different GPU speeds |
| `lockstep_global` | barrier every tick | small tests only; slow |

In `round_sync` a slow town delays others by at most one round. If a town misses the barrier (`round_timeout`), others continue and the late town is marked `lagging`; its cross-town messages carry its own tick, and receivers record the tick difference. Lag is a reported metric.

Cross-town messages are delivered at the receiver's tick `>= sender_tick + delay` mapped onto the receiver's clock: `deliver_at = max(receiver_tick + 1, sender_tick + delay)`.

## 4. Starting a distributed run

1. Operator runs `python -m mas.experiments run exp.yaml --condition connected --repeat 1` on the observer PC.
2. Runner resolves configs, builds the manifest, generates `simulation_id`.
3. Runner contacts each PC's **node agent** (small service `python -m mas.node`, always running on each PC, LAN-only, authenticated) and sends the resolved town config + manifest.
4. Node agent checks model availability (digests match manifest), starts the town service.
5. Towns connect to peers per topology, then to the observer; report `ready`.
6. Runner sends `start` when all are ready.
7. At the end (max ticks or stop), runner sends `stop`, waits for final checkpoints, collects artefacts (DB copies, logs) into `runs/<simulation_id>/`.

For development, `python -m mas.dev up --towns 3` starts three towns + observer on one machine with different ports.

## 5. What crosses the network

| Traffic | Direction | Content |
|---|---|---|
| Cross-town communication | town ↔ town | agent messages, board posts |
| Transactions | town ↔ town | trade and migration protocol messages |
| Public news | town → peers | selected `public` events (prices, founded institutions, enacted town rules), configurable |
| Heartbeat | town ↔ town, town → controller | tick, round, health |
| Events | town → observer | all events (batched) |
| Control | controller → town | start/pause/resume/stop/round barrier |

Agents' private state, memories and prompts never cross between towns.

## 6. Topology as an experimental variable

`network.topology`: `none` (isolated), `line` (A–B–C), `ring`, `star` (B in centre), `full_mesh`, or explicit edges. Towns not linked cannot exchange anything; agents in them do not see the other towns' existence beyond what the template says (e.g. "a road leads east"). Topology is validated to be symmetric.

## 7. Consistency guarantees (what we promise and what we do not)

- Each town's state is consistent and durable on its own (single-writer, transactional).
- Cross-town transactions are atomic at the protocol level (both commit or both abort) under message loss, duplication, reordering and temporary disconnection, provided both towns eventually recover.
- There is **no** global consistent snapshot. The observer reconstructs a global view from event streams, ordered by Lamport clock.
- We do not claim Byzantine fault tolerance; towns are trusted lab machines (see [README_NETWORK_SECURITY](README_NETWORK_SECURITY.md)).

## 8. Config keys

```yaml
distributed:
  time_mode: round_sync           # round length: simulation.ticks_per_round
  round_timeout_s: 120
  controller: { url: wss://192.168.1.20:8401, public_key: "ed25519:..." }
  public_news: [institution.founded, governance.rule_enacted, economy.order_filled]
node_agent:
  listen: { host: 0.0.0.0, port: 8001 }
  allowed_controllers: ["ed25519:..."]
```

## 9. Implementation notes

`mas/net/` (node, peers), `mas/node/` (node agent), `mas/experiments/controller.py` (run controller, round barrier). All network code is asyncio on `websockets`.

M6: `mas/net/` (`node.py`, `signing.py`, `faults.py`, `topology.py`, `discovery.py`), `mas/world/crosstown.py` (the cross-town protocols as World Engine state machines), `mas/town/runtime.py` (outbox/inbox in the tick transaction, round barrier). The World Engine never touches the network: it appends `CrossTownOut` items and takes `CrossTownIn` items. Topologies `none`, `line`, `ring`, `full_mesh`, `star` and explicit edge lists. `python -m mas.dev up --towns N` starts N towns as N processes on one machine (keys created if missing, run id `society-run-001-dev`, data in `data/dev/`, logs in `logs/dev/`). The run controller (`mas/experiments/controller.py`, `lockstep_global`, collecting artefacts from several PCs) is M8. Verified on one machine with three processes (`tests/integration/test_three_towns.py`); the three-PC LAN run is still to do.

## 10. Acceptance criteria

- Three towns on three PCs start from one command and stop cleanly, artefacts collected.
- In `round_sync`, towns never differ by more than one round unless one is marked `lagging`.
- Isolated topology produces zero town↔town traffic (checked by counting envelopes).

## 11. Open questions

- Should the controller be a separate PC from the observer to make the observer strictly receive-only? Proposed: same PC, separate processes and ports, separate keys.
