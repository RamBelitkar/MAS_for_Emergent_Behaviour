# Economy

**Status:** In progress (M2: inventories, recipes, bilateral trade with escrow, market order book, spoilage; cross-town trade in M6)

## 1. Purpose and scope

Resources, production, inventories, currency, markets and trade inside a town and between towns. The economy provides **incentives and constraints**; prices, specialisation, inequality and trade networks are left to emerge.

## 2. Principles

- No fixed prices. Prices form from agent offers.
- No preset employers, banks or companies in baseline runs. Agents can create businesses as institutions ([README_INSTITUTIONS](README_INSTITUTIONS.md)).
- Every unit of every resource has a traceable origin (engine invariant).

## 3. Resources

| Resource | Source | Use | Decay |
|---|---|---|---|
| food | gather (orchard, fields), craft (bread) | eat (reduces hunger) | spoils: −1% per day unless in storage |
| wood | gather (forest) | build, repair, craft, fuel in winter | none |
| stone | gather (quarry) | build | none |
| herbs | gather | craft medicine | slow |
| tools | craft (wood + stone) | gathering yield ×1.5; required for building | wear per use |
| medicine | craft (herbs) | restores health | slow |
| coins | starting endowment only (configurable); optional world income | exchange, fees, taxes | none |

Resource sets and recipes are config files; experiments may simplify (e.g. food + wood + tools only, as in the first prototype in [README_AGENT_ROLES_AND_WORKING](../02-agents/README_AGENT_ROLES_AND_WORKING.md) §13).

## 4. Production (recipes)

```yaml
recipes:
  - { id: bread,    inputs: { food: 2, wood: 1 }, outputs: { food: 3 }, ticks: 2, requires: { structure: oven } }
  - { id: tools,    inputs: { wood: 2, stone: 1 }, outputs: { tools: 1 }, ticks: 3, skill: crafting, requires: { structure: workshop } }
  - { id: medicine, inputs: { herbs: 3 }, outputs: { medicine: 1 }, ticks: 2, skill: herbalism }
```
Yield/time improve with skill. Recipes known only by some agents create reasons to specialise and trade.

## 5. Inventories and ownership

- Each agent has an inventory; each structure with storage has one; institutions have treasuries.
- Ownership changes only through engine actions: gather, craft, give, trade, market fill, fee/tax, theft (if enabled), compensation.
- Carrying capacity per agent (`max_carry`) limits hoarding without storage.

## 6. Bilateral trade

```text
A: trade.propose { to: B, offer: {food: 2}, request: {wood: 3}, expires_in: 10 }
   → engine reserves A's offered items (escrow)                     trade.proposal_sent
B: trade.accept { tx_id } → engine checks B has request → swap      trade.committed
   or trade.reject / expiry → escrow released                        trade.proposal_rejected / _expired
```
Counter-offers are new proposals referencing the previous `tx_id`. Co-location is required for in-town trades unless a courier/market is used.

## 7. Market

One or more markets (location `kind: market`). Each has a continuous double-auction **order book** per resource:
- `market.order { side: buy|sell, resource, qty, price }` — limit orders; matched by price-time priority at the resting order's price.
- Orders reserve coins/items. Unfilled orders expire after `order_ttl`.
- Agents at the market see best bid/ask and last trade price per resource; others see only what they hear or read on the board.
- Market fees, if any, come only from governance rules.

## 8. Currency

`currency_enabled: true|false` is a variable. Without currency, only barter exists — useful to study whether agents invent a medium of exchange (e.g. converge on one resource as payment). With currency, total coins are fixed after start (no inflation) unless a world income or a governance-created mint (not in baseline) exists.

## 9. Cross-town trade

Two-phase protocol between towns, carried by the network ([README_STATE_SYNCHRONIZATION](../04-network/README_STATE_SYNCHRONIZATION.md)):
1. A in town A proposes to B in town B; town A escrows A's items.
2. Town B's engine validates and delivers the proposal to B.
3. B accepts → town B escrows B's items → sends `accept`.
4. Town A commits (removes escrow, records outgoing) → sends `commit`; town B commits (delivers A's items to B, removes B's escrow); town A delivers B's items to A after `commit_ack`.
5. Any timeout before both commits → abort; escrows released; compensating events.
Delivery has travel time (`cross_town_transport_ticks`). Goods in transit belong to neither inventory and are recorded in `transit` table.

## 10. Measures produced (for the observer)

Price series per resource and market; trade volume; trade network (who trades with whom); wealth per agent (coins + valued inventory at last market prices); production per agent per recipe (division of labour); escrow failures. Definitions in [README_EMERGENCE_METRICS](../05-research/README_EMERGENCE_METRICS.md).

## 11. Config keys

```yaml
economy:
  resources_file: economy/resources_basic.yaml
  recipes_file: economy/recipes_basic.yaml
  currency_enabled: true
  starting_endowment: { coins: 20, food: 5, wood: 2 }
  endowment_inequality: 0.0       # 0 = equal; >0 = Pareto-distributed starting wealth
  max_carry: 30
  market: { enabled: true, order_ttl: 48 }
  trade: { proposal_ttl: 10 }
  theft_enabled: false
  cross_town_transport_ticks: 6
```

## 12. Events

`economy.item_produced`, `economy.item_consumed`, `economy.transfer_made`, `economy.order_placed|filled|cancelled|expired`, `trade.proposal_sent|accepted|rejected|expired`, `trade.committed|aborted`, `economy.theft_*`, `economy.item_spoiled`.

## 13. Implementation notes

M2: `mas/world/actions.py` (gather, craft, give, trade.*), `mas/world/market.py` (order book: reservations in `market:<order>` holdings, price-time priority, fill at the resting price, refund of a higher buy limit, expiry after `order_ttl`), `mas/world/state.py` (`Ledger`). Gathering with tools yields ×1.5 and wears a tool with probability 0.1; skill adds a seeded bonus. Spoilage is a daily binomial draw per perishable resource held by agents. Closed trade proposals stay in the state for 50 ticks so a late accept gets `expired` rather than `target_unavailable`. Storage structures do not yet protect items; valuation (`valuation.py`) comes with the observer metrics (M7).

## 14. Acceptance criteria

- Conservation test: sum of each resource across inventories, nodes, escrow, transit and markets changes only by production, consumption, spoilage and regeneration.
- Order matching is deterministic and tested against hand-computed books.
- A cross-town trade under message loss either commits on both sides or aborts on both.

## 15. Open questions

- Credit/loans (present in the prototype): add as `commitment` with terms, or a dedicated `loan` action? Proposed: dedicated action in a later version, so default and repayment are measurable.
