# Distributed Architecture

**Status:** In progress (M6: towns as separate processes linked peer to peer, `round_sync` barrier, topologies; offline-first start gate, catch-up and `mas.lab` multi-PC setup; the node agent / run controller across PCs is not built)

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

**Offline-first (as built).** A town never needs the network to run. The `round_sync` barrier waits only for peers that are *connected*; a peer that disconnects (cable, Wi-Fi, PC crash, reboot) drops out of the barrier at once, and the town keeps ticking on its own. Everything addressed to other towns stays in the durable outbox and everything for the observer stays in the event log; both are sent automatically on reconnection (outbox resend on link up; the observer resumes from its last acknowledged `town_sequence`). Two additions make this smooth on real PCs:
- **Start gate** (`distributed.start_gate_s`, set to 600 by `mas.lab init`): a *new* run waits at tick 0 until every peer is connected, at most that long, so the towns start together whatever order the PCs are switched on in. A timeout is logged as `sync.round_lagging` with `round: 0`.
- **Catch-up** (`distributed.catch_up`, default on): a town more than one round behind a connected peer, e.g. after a crash and `--resume`, skips the clock pacing (`tick_ms`) until it is level. The towns ahead wait for it at their next barrier for at most `round_timeout_s`.
- A lost peer is redialled with exponential backoff capped at 10 s, so a PC that comes back is found again within seconds however long it was away.

The town screen shows which of these states the town is in (connection strip, [README_TOWN_DASHBOARD](../06-desktop/README_TOWN_DASHBOARD.md) §2.1).

## 4. Starting a distributed run

1. Operator runs `python -m mas.experiments run exp.yaml --condition connected --repeat 1` on the observer PC.
2. Runner resolves configs, builds the manifest, generates `simulation_id`.
3. Runner contacts each PC's **node agent** (small service `python -m mas.node`, always running on each PC, LAN-only, authenticated) and sends the resolved town config + manifest.
4. Node agent checks model availability (digests match manifest), starts the town service.
5. Towns connect to peers per topology, then to the observer; report `ready`.
6. Runner sends `start` when all are ready.
7. At the end (max ticks or stop), runner sends `stop`, waits for final checkpoints, collects artefacts (DB copies, logs) into `runs/<simulation_id>/`.

For development, `python -m mas.dev up --towns 3` starts three towns + observer on one machine with different ports.

As built (lab PCs, no node agent yet): `python -m mas.lab` replaces steps 1–6 for one shared run. `init` on one PC writes the lab file and every PC's config and key bundle; on each PC `install`, `doctor` and `start` (the town screen in display mode, or `--headless`). Start order does not matter (start gate), and a PC that restarts resumes the same run ([README_DEPLOYMENT](../07-operations/README_DEPLOYMENT.md) §3). Experiment conditions and repeats across PCs still need the node agent; the experiment runner drives towns on one machine.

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
  start_gate_s: 0                 # new run: wait at tick 0 for all peers, at most this long (mas.lab sets 600)
  catch_up: true                  # behind a connected peer by > 1 round: skip clock pacing until level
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
