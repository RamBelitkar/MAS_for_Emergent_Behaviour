# Town Dashboard

**Status:** Implemented (M5)

## 1. Purpose and scope

The screen on each town PC: shows what is happening in that town right now and lets the operator control the run. Users: the researcher running the lab, and visitors watching a demo. It reads from the town's local API only.

## 2. Layout

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ Ashford (town-a) · Run society-run-001 · Tick 412 · Day 17 evening · Winter  │
│ ● Running   [Pause] [Stop]      Model: ● ok 1.8 s/decision   Peers: B ● C ○   │
├───────────────────────────────┬──────────────────────────────────────────────┤
│                               │ Agent list (sortable)                        │
│        TOWN MAP (2D)          │ name · activity · location · food · wealth   │
│  locations as nodes,          │ status badges (resting, travelling, …)       │
│  agents as dots,              ├──────────────────────────────────────────────┤
│  movement animated            │ Selected agent panel                         │
│                               │  identity · traits · needs bars · inventory  │
│                               │  goals · current plan · recent memories      │
│                               │  relationships (top 5) · last decisions      │
├───────────────────────────────┴──────────────────────────────────────────────┤
│ Tabs: [Timeline] [Economy] [Relationships] [Institutions] [Messages] [System]│
│  content of selected tab                                                     │
└──────────────────────────────────────────────────────────────────────────────┘
```

## 3. Tabs

| Tab | Content |
|---|---|
| **Timeline** | live event feed with filters (type, agent, location), click → event detail with causes; pause auto-scroll |
| **Economy** | resource levels per node, inventories totals, market order book and price chart per resource, trade list |
| **Relationships** | force-directed graph of the town (edge type selectable: communication, trade, trust, help, harm) |
| **Institutions** | institutions with members, charter, treasury; open proposals and vote progress; rules in force |
| **Messages** | conversations (all channels) — research view; marks private messages as private |
| **System** | tick rate, decision queue, in-flight decisions, model latency/invalid rate, deferrals, outbox sizes, peer status, disk |

## 4. Operator controls

Start, pause, resume, stop; checkpoint now; export logs. In `debug` mode only: inspect full prompt of a decision, step one tick. No control can change world state in research mode ([README_TOWN_RUNTIME](../03-world/README_TOWN_RUNTIME.md) §6).

## 5. Data flow

- Initial load: `GET /status`, `/agents`, `/world`.
- Live: `WS /stream` sends events and periodic state deltas (every tick, batched); the renderer keeps a client-side store (Zustand) and applies deltas.
- Heavy views (graphs, charts) recompute at most once per second.

## 6. What the dashboard must not do

It must not show observer metrics or detector output on town PCs during research runs: operators near town PCs might otherwise react. Only local descriptive state is shown. (The town's `/metrics/local` contains simple counts, no detector output.)

## 7. Implementation notes

`apps/desktop/renderer/src/features/town/` — `TownHeader`, `TownMap` (SVG/Canvas, positions from world layout), `AgentList`, `AgentPanel`, tab components. Visual components from [README_DESIGN_SYSTEM](README_DESIGN_SYSTEM.md); chart and graph choices in [README_VISUALIZATION](README_VISUALIZATION.md).

M5: `App.tsx` loads `/status`, `/agents`, `/world` (retrying while the service starts), back-fills `communication.message_sent` and `trade.committed` events for the relationship graph plus the latest 1500 events for the timeline, then follows `WS /stream` (events + per-tick agent deltas; reconnect with backoff). `/status` is polled every second and `/world` + `/metrics/local` every 2 s. Holdings and price charts start when the window opens (the store keeps 600 points). The Economy tab shows totals, node levels, prices, orders and trades; no inequality or concentration measures (§6). Stop asks for confirmation; Start/Pause/Resume act at once. Checkpoint-now, log export and the debug-mode controls of §4 are not implemented yet.

## 8. Acceptance criteria

- Smooth at 20 agents and 2 ticks/s (≥ 30 fps map, timeline does not lag).
- Selecting an agent shows state consistent with the latest events.
- Reconnect after service restart without reloading the app.

## 9. Open questions

- Should visitors' demo mode hide message contents? Option in settings.
