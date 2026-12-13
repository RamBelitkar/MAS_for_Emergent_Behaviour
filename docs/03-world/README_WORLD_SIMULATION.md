# World Simulation

**Status:** In progress (M2: map, time, weather, hazards, scheduled shocks, nodes, structures, needs, mortality; births and arrivals not yet)

## 1. Purpose and scope

The environment the agents live in: map, locations, time, weather and seasons, resource nodes, structures, population processes and random events. These are deterministic (seeded) processes run by the World Engine each tick, independent of the LLM.

## 2. Map

A town is a graph of **locations** (not a tile grid). Edges have a travel time in ticks.

```yaml
world_template:
  id: river_valley
  locations:
    - { id: loc-square,  kind: public,   capacity: null }
    - { id: loc-market,  kind: market }
    - { id: loc-orchard, kind: resource_area }
    - { id: loc-forest-north, kind: resource_area }
    - { id: loc-homes-east, kind: residential }
    - { id: loc-gate, kind: gate }         # leads to other towns
  edges:
    - [loc-square, loc-market, 1]
    - [loc-square, loc-orchard, 3]
    - [loc-square, loc-forest-north, 4]
    - [loc-square, loc-homes-east, 1]
    - [loc-square, loc-gate, 2]
  layout: { loc-square: [0, 0], loc-market: [1, 0], loc-orchard: [-2, 1] }   # 2D positions for the UI only
```
A graph keeps perception simple ("who is at my location") and is easy to visualise in 2D. Map templates live in `configs/worlds/` (the full example is `configs/worlds/river_valley.yaml`); a town picks one with `town.world_template`; all towns in an experiment use the same template unless the map is a variable.

## 3. Time

- `tick` → `hour` (`ticks_per_day`) → `day` → `season` (`days_per_season`: spring, summer, autumn, winter).
- Night: actions outside take longer (`night_travel_factor`) and some nodes are closed.
- Time of day and season are in every observation.

## 4. Environment

| Variable | Values | Effect |
|---|---|---|
| season | 4 | regeneration multipliers per resource |
| weather | clear, rain, storm, cold | travel time, regeneration, needs (cold → energy loss without shelter) |
| hazards | none, flood, fire, illness | scheduled or random; damage structures, health |

Weather is a seeded Markov chain per town (`transition matrix` per season).

## 5. Resources and nodes

```yaml
resources: [food, wood, stone, herbs, tools, coins]   # economy resources file; short form of [{id: food}, ...]
world_template:
  nodes:
    - { id: node-orchard-1, location: loc-orchard, resource: food, level: 40, capacity: 60,
        regen: { base: 2.0, per_season: { winter: 0.2, summer: 1.5 } }, skill: gathering }
    - { id: node-forest-north-1, location: loc-forest-north, resource: wood, level: 80, capacity: 100,
        regen: { base: 1.0 } }
```
- Regeneration each tick: `level += base × season_mult × weather_mult × f(level/capacity)` with logistic `f` so overused nodes regrow slowly (tragedy-of-the-commons dynamics possible but not forced).
- Resource level is an independent variable (scarce / normal / abundant = multipliers on `capacity` and `base`).
- Agents see node levels only as coarse labels (`plenty`, `some`, `low`, `empty`) when present at the location.

## 6. Structures

Houses (shelter: reduces cold effects, raises safety need satisfaction), workshops (required for some recipes), storage (protects items from theft/decay), market stall. Each has durability that decays; repair uses resources. Owned by an agent or an institution.

M2 values (in `mas/world/actions.py`; to move into the economy config when experiments need to vary them):

| Structure | Cost | Ticks | Needs tools | Effect in M2 |
|---|---|---|---|---|
| house | 10 wood, 5 stone | 6 | yes | shelter for its owner (safety, no extra energy loss in storm/cold) |
| workshop | 8 wood, 4 stone | 8 | **no** — tools are first made in a workshop | required by recipes with `requires.structure: workshop` at that location |
| oven | 6 stone, 2 wood | 4 | yes | required by `bread` |
| storage, market_stall | 6 wood / 4 wood | 4 / 3 | yes | none yet |

Durability falls 0.01 per day; `repair` costs 2 wood and adds 0.3; a fire hazard removes 0.4.

## 7. Needs processes (per agent per tick)

```
food    += hunger_rate                   ; eating reduces
energy  -= activity_cost                 ; resting restores
safety  ← f(shelter, recent threats, neuroticism)
belonging ← rises with time since last social interaction, scaled by extraversion
knowledge ← rises slowly, lowered by exploring/researching/learning
```
M2 rates per tick: energy −0.004 idle, −0.008 busy, +0.06 resting, −0.004 extra in storm/cold without a house; `rest` need = 1 − energy; belonging +0.003 × (0.5 + extraversion), knowledge +0.002 × (0.5 + openness); eating one food lowers `food` by 0.25. Needs crossing 0.5 or 0.8 emit `agent.need_changed`.

When `food` stays at 1.0 for `starvation_ticks`, health falls. Health 0 → `incapacitated`; whether agents can die is a world setting (`mortality: off|on`). Default **off** for most experiments (agents become incapacitated and recover slowly) to keep population constant. M2: starving health −0.02 per tick; incapacitated agents recover +0.005 per tick whatever their needs and become active again at 0.3 health.

## 8. Population processes

| Process | Default | Option |
|---|---|---|
| Births | off | `on` with rate depending on food surplus |
| Arrivals (new agents from outside) | off | scheduled arrivals to test newcomer integration |
| Leaving | off | agents can `migrate.request` to another town in connected runs |
| Death | off | `mortality: on` |

Keeping population fixed is the default because many metrics are sensitive to size.

## 9. Random and scheduled events

- **Random** (seeded per town): storms, good harvest, illness, lost item. Rates in config. Each emits `world.random_event_occurred` with the RNG draw for audit.
- **Scheduled** (experiment shocks): e.g. `{ tick: 500, kind: drought, duration: 100, effect: { food.regen: 0.3 } }`. Shocks are part of the condition and recorded.

## 10. Knowledge

Agents start knowing only some nodes and recipes ([README_AGENT_PERSONALITY](../02-agents/README_AGENT_PERSONALITY.md) §5). `explore` reveals nodes; `research` can unlock recipes; knowledge spreads through messages. Knowledge is per agent (`agent_knowledge` table), objective (the engine knows who knows what), used to filter observations and permitted recipes.

## 11. Config keys

```yaml
world:
  resource_level: normal          # scarce | normal | abundant
  weather: { enabled: true }
  hazards: { rate_per_day: 0.02 }
  mortality: off
  population_processes: { births: off, arrivals: [] }
  scheduled_events: []
  night_travel_factor: 1.5
needs:
  hunger_rate: 0.01
  starvation_ticks: 48
```

## 12. Events

`world.environment_changed`, `world.random_event_occurred`, `world.resource_changed` (aggregated per node per N ticks to limit volume), `agent.need_changed` (threshold crossings), `world.structure_built|damaged|repaired`, `agent.status_changed`.

## 13. Implementation notes

`mas/world/processes.py` (per-tick processes, in this order: environment, finished activities, needs and health, node regeneration, daily spoilage and decay, expiry of trades, orders, messages and commitments), `mas/world/clock.py` (time), `mas/world/setup.py` (initial state: nodes scaled by `resource_level`, roles by largest remainder, traits with optional Gaussian-copula correlations, endowments). The map is a small graph; shortest paths are precomputed (Floyd–Warshall) instead of using networkx.

Every random draw uses a stream derived from `(seed, town, purpose, tick)`, so a tick depends only on the state before it — which is what makes resume and replay exact. Weather changes every quarter day: it stays with probability 0.5, otherwise it is drawn from the season's distribution. Hazards are drawn once a day at `hazards.rate_per_day`: flood (a node loses 20%), fire (a structure loses 0.4 durability), illness (an agent loses 0.2 health). Scheduled-event `effect` keys: `<resource>.regen`, `travel`, `hunger` (multipliers while the shock lasts). `births`/`arrivals` raise a setup error until they are implemented.

## 14. Acceptance criteria

- With no agents, 1000 ticks produce identical world states for the same seed.
- Resource levels stay within [0, capacity].
- A scheduled shock appears at the configured tick in every repeat.

## 15. Open questions

- Should towns in one experiment get different maps/resources to create trade incentives? (Specialisation between towns is likely needed for cross-town trade to matter.) Proposed: same map, different resource mix per town as a configurable option.
