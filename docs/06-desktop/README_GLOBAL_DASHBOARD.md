# Global Dashboard

**Status:** In progress (M7: society overview, pattern detail, predictions, pixel town views and system screens in `prototype/frontend/`, served by the observer. Metrics explorer, agent explorer, experiment runner and offline datasets come in M8.)

## 1. Purpose and scope

The observer PC's screen: the whole society across all towns, metrics over time, detected patterns with evidence, predictions, and experiment progress. Reads from the observer API only ([README_OBSERVER_SYSTEM](../05-research/README_OBSERVER_SYSTEM.md) §9).

## 2. Screens

### 2.1 Society overview
```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ Experiment exp-connectivity · condition connected · repeat 2/5 · Round 41    │
├──────────────┬──────────────┬──────────────┬─────────────────────────────────┤
│ Town A       │ Town B       │ Town C       │ Society network                 │
│ ● tick 412   │ ● tick 409   │ ◐ lagging    │  towns as large nodes,          │
│ 12 agents    │ 12 agents    │ 12 agents    │  cross-town ties as edges       │
│ Gini 0.31    │ Gini 0.44    │ Gini 0.29    │  (thickness = messages/trades)  │
│ Coop 0.62    │ Coop 0.48    │ Coop 0.66    │                                 │
├──────────────┴──────────────┴──────────────┴─────────────────────────────────┤
│ Key metrics over time (small multiples, one line per town + society)         │
├──────────────────────────────────────────────────────────────────────────────┤
│ Pattern feed: candidate patterns with strength/confidence, newest first      │
└──────────────────────────────────────────────────────────────────────────────┘
```

### 2.2 Metrics explorer
Choose metric(s), level (town/society), towns, window; line charts with CIs; change points marked; compare with another run or condition average.

### 2.3 Pattern detail
For one pattern report: description, checks passed, metrics that triggered it, involved agents, **evidence timeline** (the event chain), graph of involved agents highlighted, link to raw events.

### 2.4 Agent explorer (global)
Search any agent in any town; trajectory charts; strategy cluster; influence ranking; cross-town contacts.

### 2.5 Networks
Communication/trade/trust graphs per town and society; time slider; community colouring.

### 2.6 Predictions
Current probabilities per target and scope with horizon; alarm history; (after the run) which alarms were correct and their lead time.

### 2.7 Experiment runner
List of experiments and runs, status, health (faults, invalid output rate, lag), start next run, stop run, open run report. Only screen with control actions; it uses the controller, not the observer ingestion channel.

### 2.8 System
Ingestion lag per town, events/s, gaps detected, PC telemetry (GPU/CPU/RAM per PC), model latency per model.

## 3. Passivity reminder

The global dashboard is on the observer PC. Operators must not act on detector output during baseline runs (no manual interventions); the runner offers no intervention controls in research mode. A banner shows "Passive observation — mitigation OFF" or "Mitigation ON (policy …)".

## 4. Data flow

Observer API: REST for history (paginated, windowed), WebSocket for live metrics/pattern updates. Large graphs fetched per time window.

## 5. Implementation notes

Planned: `apps/desktop/renderer/src/features/observer/` — `SocietyOverview`, `MetricsExplorer`, `PatternDetail`, `AgentExplorer`, `Networks`, `Predictions`, `ExperimentRunner`, `SystemHealth`.

As built (M7): a separate React/Vite app, **`prototype/frontend/`**. The observer API serves it at http://127.0.0.1:8302/, and `prototype/electron/` wraps it in a window that starts the observer if none is running. It uses the same pixel-HUD theme as the town app's pixel view, and the same framework-free pixel renderer (`apps/desktop/renderer/src/pixel/`, imported through the `@pixel` alias). Screens:

| Tab | Content | Doc section |
|---|---|---|
| Society | town strip (tick, agents active, institutions, rules, link), 8 metric small multiples (one line per town + society, fixed colour per town, legend, hover crosshair), interaction graph for the last 200 ticks coloured by town, latest pattern candidates | §2.1, §2.5 |
| Patterns | filterable feed; detail with explanation, strength and confidence, scope, window, metrics, checks, agents, evidence event ids, and the recorded recommendation | §2.3 |
| Predictions | precision, recall, mean lead time, open warnings; current risk per agent; scored warnings (caught, missed, false alarm); attributions for every agent that went down | §2.6 |
| Towns | each town drawn in pixel art from the observer's own copy (state samples), with an agent card, the town's patterns and an activity feed | — |
| System | per-town link, events, last sequence, lag behind the leading town, gaps, batches, last received; monitor cost; "acks only" traffic | §2.8 |

The header always shows "Passive observation · mitigation OFF" (§3). Screenshots: [8-observer-society](screenshots/8-observer-society.png), [9-observer-patterns](screenshots/9-observer-patterns.png), [10-observer-predictions](screenshots/10-observer-predictions.png), [11-observer-towns](screenshots/11-observer-towns.png), [12-observer-system](screenshots/12-observer-system.png).

## 6. Acceptance criteria

- Shows 3 towns live with < 5 s lag behind ingestion. (M7: polls every 2 s; verified with 3 live towns.)
- Pattern detail evidence links open the exact events.
- Works offline on an exported dataset (open a run from `datasets/`).

## 7. Open questions

- Should the overview show agents' messages at all? Useful for demos; heavy for screens. Default: in Pattern detail and Agent explorer only.
