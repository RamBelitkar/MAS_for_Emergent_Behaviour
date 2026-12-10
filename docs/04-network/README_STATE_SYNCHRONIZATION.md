# State Synchronisation

**Status:** Design

## 1. Purpose and scope

Which information is shared between towns, how shared views are kept up to date, and the protocols for changes that involve two towns (trades, migration). Rule: **each town owns its state; others hold only copies or make requests.**

## 2. What is shared

| Data | Owner | Shared as | Freshness |
|---|---|---|---|
| Town public profile (name, population size, markets, institutions founded) | each town | `news` envelopes on change + snapshot on connect | eventual |
| Public prices (last trade price per resource at its markets) | each town | `news` every `price_news_every` ticks | eventual, may be stale |
| Enacted town-scope rules | each town | `news` | eventual |
| Board posts addressed cross-town | sender town | `communication` | per message |
| Agent directory (agents known to have contacted another town) | each town | learned through messages only | — |
| Agent private state, memories, inventories | — | never shared | — |

Remote information in a town is stored as **remote views** (`remote_views` table) with `as_of_tick` and `source_town`. Agents see remote information with its age ("prices in Town B, 30 ticks ago").

## 3. Sync on connect

When a link comes up (first time or after a partition):
1. Each side sends `sync_request { last_link_seq_received, last_news_lamport }`.
2. The other side replies with missed `news` (or a current public snapshot if the gap is large) and resends unacked outbox envelopes.
3. Both emit `network.reconciled` with counts.

## 4. Cross-town trade (two-phase)

States per transaction, stored in both towns (`xtx` table):

```text
Initiator town A                          Responder town B
──────────────────                        ──────────────────
PROPOSED (escrow A items) ── propose ──►  RECEIVED (validate, deliver to agent B)
                                          agent B accepts → ACCEPTED (escrow B items)
                          ◄── accept ───
COMMITTED (A items → transit) ─ commit ─► COMMITTED (B items → transit; A items queued for delivery)
                          ◄── commit_ack
DONE (B items delivered to agent A        DONE (A items delivered to agent B
      after transport_ticks)                    after transport_ticks)

Abort paths: reject / expiry / timeout before COMMITTED on A → ABORTED (release escrow) ─ abort ─►
             B releases escrow. After A has COMMITTED, the transaction can no longer abort;
             B must commit when it receives commit (it already escrowed), retried until acked.
```
Key point: B escrows before saying `accept`, and A decides commit. Once A commits, B is obliged to finish; because B's items are already in escrow, finishing cannot fail for lack of resources. Every message is idempotent by `(tx_id, step)`.

Timeouts: `propose_ttl` (agent B's time to answer), `accept_timeout` (A waiting for accept), after which A aborts. If A crashes after commit, recovery resends `commit` from the outbox.

## 5. Agent migration

```text
A: migrate.request(to=town-b) → town A sends migration_offer {public profile, skills, carried items}
B: accepts per its rules (capacity, governance rule e.g. "require" membership) → migration_accept
A: agent leaves (status migrating, items to transit, memories exported) → migration_commit {full agent bundle}
B: creates agent with same agent_id, current_town = town-b, imports memories → migration_done
```
The **agent bundle** includes identity, traits, memories, beliefs, goals, subjective assessments, skills, carried items, model profile id. The receiving town must have that model profile available or apply its `migration_model_policy` (`keep`, `map`, `reject`) — recorded, since changing model changes the agent.

Objective relationship records stay with each town (history happened there); the bundle includes a summary of the agent's own relationship records for its memory.

## 6. Conflicts

There are no write-write conflicts by design: only one town writes each piece of state. "Conflicts" are protocol races, e.g. agent B accepts after A's timeout aborted the transaction — B receives `abort`, releases escrow, and agent B gets the outcome `expired`.

## 7. Config keys

```yaml
sync:
  price_news_every: 24
  snapshot_if_gap_over: 500        # news items
  trade: { propose_ttl: 10, accept_timeout_ticks: 20 }
  migration: { enabled: false, model_policy: keep, capacity: 20 }
```

## 8. Events

`trade.*` (with `cross_town: true`), `agent.migrated_out|in`, `sync.remote_view_updated`, `network.reconciled`.

## 9. Implementation notes

`mas/net/protocols/trade.py`, `migration.py`, `news.py` — each a state machine persisted in SQLite; transitions triggered by envelopes, ticks (timeouts) and agent actions. Unit-tested as pure state machines with all message orders.

## 10. Acceptance criteria

- Model-checked (exhaustive small-scope test) trade protocol: for all interleavings of loss/duplication/crash at each step, final states are both `DONE` or both `ABORTED`, and resources are conserved across both towns plus transit.
- A migrated agent keeps its ID, memories and goals.

## 11. Open questions

- Should migrants keep their original model if the destination PC cannot serve it (requires remote model access to origin PC)? Proposed default: `keep` via remote endpoint, recorded.
