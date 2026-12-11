# Peer-to-Peer Network

**Status:** Implemented (M6: stage 1 static peers, stage 2 mDNS; stage 3 not planned)

## 1. Purpose and scope

The transport between towns: connections, discovery, message envelopes, acknowledgements and routing. Each town runs one **net node**. The staged approach follows §3.7 of [README_ARCHITECTURE_ELECTRON](../01-project/README_ARCHITECTURE_ELECTRON.md).

## 2. Stages

| Stage | Transport | Discovery | Status |
|---|---|---|---|
| 1 | WebSocket on the LAN (TLS optional, `security.tls`) | static peer list in config | implemented (M6) |
| 2 | same | mDNS/DNS-SD (`_mas-town._tcp.local`) via `zeroconf`, still checked against allow-list | implemented (M6) |
| 3 | optional WebRTC DataChannels (aiortc) with a signalling service | via signalling | only if towns must run across networks/NAT |

Stage 1 is sufficient for a lab LAN. Each link is a single long-lived WebSocket; the town with the lower `town_id` dials (avoids duplicate connections).

## 3. Envelope

```jsonc
{
  "envelope_id": "env-01JF…",
  "protocol_version": 1,
  "simulation_id": "society-run-001",
  "from_town": "town-a",
  "to_town": "town-b",
  "kind": "communication" | "trade" | "migration" | "news" | "heartbeat" | "ack" | "sync_request" | "sync_response",
  "idempotency_key": "msg-01JF…",
  "sender_tick": 412,
  "lamport": 5531,
  "link_seq": 88,
  "body": { ... },
  "sent_at": "2026-12-09T10:30:00Z",
  "signature": "ed25519:…"
}
```
- `link_seq`: per (from, to) link, increasing — detects gaps.
- `idempotency_key`: the business ID (message, transaction step) so duplicates are recognised even across reconnects.
- `signature`: over the canonical JSON of all other fields ([README_NETWORK_SECURITY](README_NETWORK_SECURITY.md)).

## 4. Delivery semantics

**At-least-once delivery + idempotent processing = effectively once.**

1. Sender writes the envelope into its **outbox** table in the same transaction as the event that caused it.
2. Net node sends; waits for `ack { envelope_id }`.
3. Receiver: verify signature → check `simulation_id`, `to_town` → if `idempotency_key` already processed, re-ack and drop (`network.duplicate_dropped`) → else process in one DB transaction that also records the key in `inbox_processed` → ack.
4. No ack within `ack_timeout` → retry with exponential backoff; outbox keeps the envelope until acked or `expires_at`.

Ordering: per link, the receiver processes envelopes in `link_seq` order, holding out-of-order ones up to `reorder_window`; protocols do not rely on cross-link order.

## 5. Heartbeats

Every `heartbeat_s` (default 5 s): `{tick, round, run_state, outbox_size}`. Three missed heartbeats → peer `disconnected` (`network.peer_disconnected`). The town keeps running; cross-town actions to that peer are queued or rejected per protocol (see [README_FAULT_TOLERANCE](README_FAULT_TOLERANCE.md)).

## 6. What agents see

Agents in town A see town B only through: messages from B's agents, B's public news (as board items "news from Town B"), trades, and migrants. The connection status is shown as a world fact ("the road to Town B is closed") when a peer is disconnected for longer than `road_closed_after` ticks, so disconnection has a world meaning rather than a silent failure.

## 7. Fault injection (testing and experiments)

A layer between net node and socket can drop, duplicate, delay and reorder envelopes, or simulate partitions on a schedule:
```yaml
network:
  fault_injection: { enabled: true, drop: 0.2, duplicate: 0.1, delay_ms: [0, 2000], reorder: 0.1,
                     partitions: [{ from_tick: 300, to_tick: 360, towns: [town-c] }] }
```
Used in integration tests and, optionally, as an experimental condition ("unreliable roads").

## 8. Config keys

```yaml
network:
  listen: { host: 0.0.0.0, port: 8201 }
  discovery: static
  peers:
    - { town_id: town-b, url: "wss://192.168.1.12:8201", public_key: "ed25519:..." }
  ack_timeout_s: 3
  retry: { base_s: 1, max_s: 60 }
  heartbeat_s: 5
  reorder_window: 50
  road_closed_after: 20
  max_envelope_bytes: 65536
```

## 9. Events

`network.peer_connected`, `network.peer_disconnected`, `network.message_retried`, `network.duplicate_dropped`, `network.envelope_rejected` (bad signature/simulation), `network.partition_detected`, `network.reconciled`.

## 10. Implementation notes

`mas/net/node.py` (connection manager), `envelope.py` (model + canonical JSON + signing), `outbox.py`, `inbox.py`, `discovery.py`, `faults.py`. Protocol handlers register by `kind`: `node.register("trade", TradeProtocol(...))`.

M6 as built: one module, `mas/net/node.py` (`NetNode`), with envelopes in `mas/contracts/net.py`, signing in `mas/net/signing.py`, the outbox and inbox tables in `mas/storage/store.py` (`NetStore`), faults in `mas/net/faults.py` and mDNS in `mas/net/discovery.py`. Protocol logic is not in the node: it lives in the World Engine (`mas/world/crosstown.py`), and the node only moves bodies. Links: the lower `town_id` dials; both sides send a challenge, then a signed Hello (town id, simulation id, protocol version, the other side's challenge). Envelopes are released per link in `link_seq` order with the reorder window; delivery tick = max(local tick + 1, sender tick + `communication.cross_town_delay`). On every (re)connect the retry state is reset, all unacked envelopes are resent, and `sync_request`/`sync_response` complete with `network.reconciled`.

Discovery `mdns`: each town announces `<town_id>._mas-town._tcp.local.` (TXT: town id, simulation id, protocol) and browses; a found town is used only if it is on `network.peers` (key pinned) and runs the same simulation, and the Hello still decides. Peers may then omit `url`. Optional mutual TLS (`security.tls`) uses `wss://`.

## 11. Acceptance criteria

- Two towns exchange 10 000 messages with 20% drop and 10% duplication: every message processed exactly once.
- Killing and restarting a town: its outbox resumes, nothing lost.
- An envelope with a bad signature or wrong `simulation_id` is rejected and logged.

## 12. Open questions

- Stage 3 (WebRTC) is only needed if PCs are on different networks; confirm the lab setup.
