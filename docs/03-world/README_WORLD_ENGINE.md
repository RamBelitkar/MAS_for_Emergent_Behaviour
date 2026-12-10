# World Engine

**Status:** Design

## 1. Purpose and scope

The World Engine is the only writer of objective world state. It receives action proposals from agents (and requests from other towns), validates them against state and rules, applies accepted ones atomically, and emits events. It also runs the deterministic world processes defined in [README_WORLD_SIMULATION](README_WORLD_SIMULATION.md).

Principle (from [README_ARCHITECTURE_ELECTRON](../01-project/README_ARCHITECTURE_ELECTRON.md) §3.3): the LLM never edits state. It proposes; the engine decides.

## 2. Validation pipeline

```text
proposal
  │ 1. schema         – action_type known, parameters match its schema
  │ 2. actor          – agent exists, status allows acting, belongs to this town
  │ 3. permission     – action permitted for the agent's roles/skills; institution/office rights
  │ 4. location       – target reachable/addressable from the agent's location
  │ 5. resources      – inputs available (inventory, coins, node level)
  │ 6. rules          – world rules + enacted governance rules (may forbid, tax, or require)
  │ 7. conflicts      – same resource claimed by several proposals this tick (resolved in seeded order)
  │ 8. apply          – one DB transaction: state changes + events
  ▼
outcome: accepted | partial | rejected(reason) | failed(cause) | pending(waiting on other party)
```

Proposals of one tick are resolved in a **seeded random order** so no agent is systematically first. The order is recorded (`resolution_index` in the outcome event).

## 3. Action catalogue (initial)

| Action | Parameters | Duration (ticks) | Effects |
|---|---|---|---|
| `move` | `to: loc_id` | path length | location changes on arrival; agent busy while travelling |
| `gather` | `node_id, resource, qty` | 1 per unit | node level −, inventory +; skill `gathering` affects yield |
| `craft` | `recipe_id, qty` | recipe time | inputs −, outputs + ([README_ECONOMY](README_ECONOMY.md)) |
| `build` / `repair` | `structure_type / structure_id, location` | recipe time | creates/repairs a structure |
| `eat` / `rest` | `resource` / `ticks` | 1 / n | needs and energy change |
| `give` | `to, items` | 1 | transfer (co-located or via courier) |
| `trade.propose` / `trade.accept` / `trade.reject` / `trade.cancel` | see economy | 1 | two-party exchange |
| `market.order` / `market.cancel` | `side, resource, qty, price` | 1 | order book |
| `communication.send` | see [README_AGENT_COMMUNICATION](../02-agents/README_AGENT_COMMUNICATION.md) | 0–1 | message delivery |
| `commitment.make` / `commitment.fulfil` | `to, description, due_tick, terms` | 0 | promise record |
| `explore` | `direction or area` | n | may reveal nodes (knowledge) |
| `research` | `topic` | n | may unlock a recipe (seeded success chance × skill) |
| `institution.*` | see [README_INSTITUTIONS](README_INSTITUTIONS.md) | 1 | |
| `governance.*` | see [README_GOVERNANCE](README_GOVERNANCE.md) | 1 | |
| `steal` | `target, item` | 1 | only if `economy.theft_enabled` |
| `migrate.request` | `town_id` | — | starts cross-town migration |
| `wait` | — | 1 | nothing |

Each action is a class with `schema`, `duration`, `validate(state, proposal)`, `apply(tx, proposal)`. Adding an action = one class + one row in this table.

## 4. Rejection reasons

Fixed codes so analysis can count them: `unknown_action`, `invalid_parameters`, `actor_unavailable`, `not_permitted`, `unreachable`, `insufficient_resources`, `node_depleted`, `forbidden_by_rule`, `rate_limited`, `conflict_lost`, `target_unavailable`, `expired`, `cross_town_unreachable`.

The reason (and a one-line human explanation) is returned to the agent in its next observation.

## 5. Atomicity and conflicts

- One action = one database transaction including all its events.
- Multi-step actions (travel, crafting) create an `activity` row; the effect is applied at completion; interruption (e.g. agent incapacitated) emits `world.action_failed` and returns unconsumed inputs.
- Two agents gathering the last 3 units: first in the seeded order gets what it asked for, the second gets `partial` or `rejected(node_depleted)`.
- Cross-town actions use the propose/accept/commit protocol ([README_STATE_SYNCHRONIZATION](../04-network/README_STATE_SYNCHRONIZATION.md)); the local half is applied only at commit.

## 6. Rules engine

Rules are data, not code:
```jsonc
{ "rule_id": "rule-…", "source": "world" | "governance:prop-…",
  "applies_to": { "action_type": "market.order", "location": "loc-market" },
  "effect": { "kind": "fee", "resource": "coins", "amount": 1, "to": "inst-…treasury" },
  "active_from_tick": 300, "active_until_tick": null }
```
Effect kinds: `forbid`, `fee`/`tax` (fixed or %), `require` (permission/membership), `limit` (max qty per period), `reward`. Governance can only enact rules from these kinds, so agents can create laws without being able to write arbitrary code.

## 7. Compensating events

Events are never changed. If a bug or a cross-town abort requires undoing, the engine applies a compensating action and emits `world.compensation_applied` referencing the original events.

## 8. Invariants (tested)

- No negative inventory or node level.
- Resource conservation: total change of each resource = production − consumption − decay + regeneration (every change has a cause event).
- Coins are created only by configured world sources (e.g. starting money) — never by agents.
- An agent is in exactly one location (or travelling between two).
- Every state change has an event; replay reproduces state.

## 9. Config keys

```yaml
world_engine:
  resolution_order: seeded_random
  actions_enabled: [move, gather, craft, build, repair, eat, rest, give, trade, market, communication,
                    commitment, explore, research, institution, governance, migrate, wait]
  rejection_feedback: reason_and_text
```

## 10. Implementation notes

`mas/world/engine.py` (`WorldEngine.resolve(proposals, tick)`), `mas/world/actions/*.py`, `mas/world/rules.py`, `mas/world/state.py` (repository access), `mas/world/invariants.py` (checks run in tests and optionally every N ticks in debug mode).

## 11. Acceptance criteria

- Property tests (Hypothesis) with random proposal streams never break the invariants.
- Every rejection code is reachable by a test.
- Proposals in one tick are resolved in the same order for the same seed.

## 12. Open questions

- Should some actions be partially observable to others (e.g. theft seen only by co-located agents)? Proposed: yes — each action defines its visibility.
