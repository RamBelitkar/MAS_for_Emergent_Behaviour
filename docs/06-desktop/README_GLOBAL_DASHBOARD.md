# Global Dashboard

**Status:** Design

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

`apps/desktop/renderer/src/features/observer/` — `SocietyOverview`, `MetricsExplorer`, `PatternDetail`, `AgentExplorer`, `Networks`, `Predictions`, `ExperimentRunner`, `SystemHealth`.

## 6. Acceptance criteria

- Shows 3 towns live with < 5 s lag behind ingestion.
- Pattern detail evidence links open the exact events.
- Works offline on an exported dataset (open a run from `datasets/`).

## 7. Open questions

- Should the overview show agents' messages at all? Useful for demos; heavy for screens. Default: in Pattern detail and Agent explorer only.
