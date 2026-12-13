# Town Dashboard

**Status:** Implemented (M5; pixel town view added in M7, §8; connection strip and display mode for the lab PCs, §2.1)

## 1. Purpose and scope

The screen on each town PC: shows what is happening in that town right now and lets the operator control the run. Users: the researcher running the lab, and visitors watching a demo. It reads from the town's local API only.

## 2. Layout

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ Ashford (town-a) · Run society-run-001 · Tick 412 · Day 17 evening · Winter  │
│ ● Running   [Pause] [Stop]      Model: ● ok 1.8 s/decision                   │
├──────────────────────────────────────────────────────────────────────────────┤
│ ● Online: connected to Town B and Town C and the observer   [B ●] [C ●] [Obs]│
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

### 2.1 Connection strip

One line under the header, in both the pixel view and the dashboard, from `/status` → `connectivity` ([README_FAULT_TOLERANCE](../04-network/README_FAULT_TOLERANCE.md) §8). It says in plain words what the town is doing with the network and always that the town keeps running; on the right one chip per peer town (state, its tick, queued messages) and one for the observer (events still to send). Hidden for a town without peers or observer.

| State | Strip says |
|---|---|
| start gate | ● Waiting for Town B and Town C to start. The run begins when every town is connected, or when the start window ends. |
| online | ● Online: connected to Town B and Town C and the observer. All links up (· sending N saved messages while a backlog drains). |
| partial | ● Town B not reachable: this town keeps running. N messages saved and sent automatically when the network is back. |
| offline | ● Offline since tick 197: this town keeps running on its own. 14 messages and 654 observer events saved and sent automatically when the network is back. |
| barrier | ● Waiting for Town C to finish round 12. |
| catching up | ● Catching up with the other towns. Running at full speed until this town is level with the others. |

Screenshots from a three-town run on one PC with town-b, town-c and the observer stopped and started again: [waiting](screenshots/13-conn-waiting.png), [online](screenshots/14-conn-online.png), [partial](screenshots/15-conn-partial.png), [offline](screenshots/16-conn-offline.png), [back online](screenshots/17-conn-back.png).

**Display mode** (`--display`, used by `python -m mas.lab start` on a town PC): the window opens full screen on the pixel town view, the connection strip is larger, and the display does not go to sleep. Everything else is the same app; the operator can still switch to the dashboard.

## 3. Tabs

| Tab | Content |
|---|---|
| **Timeline** | live event feed with filters (type, agent, location), click → event detail with causes; pause auto-scroll |
| **Interactions** | interaction rate over time, interactions by kind, residents ranked by interactions (§3.1) |
| **Economy** | resource levels per node, inventories totals, market order book and price chart per resource, trade list |
| **Relationships** | force-directed graph of the town (edge type selectable: communication, trade, trust, help, harm) |
| **Institutions** | institutions with members, charter, treasury; open proposals and vote progress; rules in force |
| **Messages** | conversations (all channels) — research view; marks private messages as private |
| **System** | tick rate, decision queue, in-flight decisions, model latency/invalid rate, deferrals, outbox sizes, peer status, disk |

### 3.1 Interaction rate

How much residents act towards each other; the line goes up when they interact more and down when they interact less. Served by `GET /metrics/interactions` (`mas/town/interactions.py`), a descriptive count like the rest of the town screen, not an observer metric.

- **Interaction**: one resident acting towards another. A message to someone (direct, nearby, group or cross-town direct; board posts address nobody and are not counted) counts once per recipient; a committed trade once per pair of residents; a gift, a promise (`commitment.made`) and a theft attempt once each. Both residents count it in their own totals.
- **Window**: half a day (`ticks_per_day / 2`, 12 ticks by default). Only completed windows are plotted.
- **Rate**: interactions per active resident per day = interactions in the window ÷ active residents × windows per day. Dividing by active residents keeps a bigger town from looking more interactive just because it is bigger.
- **Smoothed rate**: the rate averaged over the last four windows (two days). This is the main line and the HUD value, because a single half-day holds few interactions and jumps around; the raw half-day rate is drawn next to it.
- Shown in the **Interactions** tab (tiles: smoothed rate with its change since half a day ago, interactions in the last window, interactions with other towns, active residents with no interaction; the two line charts; residents ranked by interactions in the last window with totals and distinct partners) and as a sparkline panel in the pixel view (§8).

Screenshots from a mock-agent run: [Interactions tab](screenshots/18-interactions-tab.png), [pixel view panel](screenshots/19-interaction-rate-pixel.png). With mock agents the rate stays low (about 0.5 per resident per day) because their rules talk and trade rarely; LLM agents are expected to differ, which is what the chart is for.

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

## 8. Pixel town view

The default view of the town app since M7 (the header's **Town / Dashboard** switch; the choice is remembered). It shows the same live data as the dashboard as a pixel-art town, after the user's "Riverview" mock-up:

```text
┌ ASHFORD  ♥ Population 10/12  ● Coins 190  ✿ Food 35  ⚑ Institutions 1  ▤ Rules 1      Day 13 · Night · Summer · Clear  Tick 315 ┐
├ TOWN OVERVIEW ───────┬──────────────────────── pixel map ────────────────────────┬ AGENT CARD ─────────────┤
│ agents active/down   │  buildings by location kind and resource; roads; river;   │ portrait, role, status, │
│ trades, messages,    │  agents walk the roads between locations, idle around     │ place, activity, coins, │
│ goods made, thefts   │  where they are, show bubbles (coin, talk, hammer, Zz, !) │ health/energy/needs,    │
│ (last 100 ticks)     │  name plates: "Market · 2 here · 2 on the road"           │ goal, inventory,        │
│ resource node levels │  day/night light, seasons, rain/snow   [+][−][⤢]  ┌minimap┐│ relationships, skills   │
├ INTERACTION RATE ────┤                                                   └───────┘│ (or the resident list)  │
│ 0.5 /resident/day ▲  │  (sparkline of the 2-day average, §3.1)                    │                         │
├ AGENT ACTIVITY ──────┤                                                   └───────┘│ (or the resident list)  │
│ "Resident 002 traded 2 food to Resident 011 for 1 wood" …                         │                         │
└──────────────────────┴────────────────────────────────────────────────────────────┴─────────────────────────┘
```

- **Drawn from data only.** Buildings follow the location kind (`public` → hall, square and fountain; `market` → stalls; `residential` → houses and a well; `workshop_area` → workshops and an anvil; `gate` → wall and towers) and the resources at `resource_area` locations (food → fields, barn and windmill; wood → forest and log pile; stone → rocks and a mine; herbs → gardens). Agent-built structures appear as small huts. Names come from location ids, never from invented labels.
- **Movement is display only.** When an agent's reported location changes, the sprite walks the road path. Between reports agents idle inside their location. Nothing the renderer animates is read back as state.
- **Descriptive only.** The overview shows counts and stocks. The feed describes what agents did, and agent text is shown as plain text. No observer metric, detector output or prediction appears on a town PC (§6).
- Pan by dragging, zoom with the wheel or buttons, click an agent to open its card, click a feed line to select its actor, "Find on map" to centre it, "Full details" to open the dashboard panel.
- Code: `apps/desktop/renderer/src/pixel/` (renderer, terrain, sprites, palette, feed; framework-free, shared with the observer) and `features/pixel/` (React HUD). Screenshot: [7-town-pixel](screenshots/7-town-pixel.png).

## 9. Acceptance criteria

- Smooth at 20 agents and 2 ticks/s (≥ 30 fps map, timeline does not lag).
- Selecting an agent shows state consistent with the latest events.
- Reconnect after service restart without reloading the app.

## 10. Open questions

- Should visitors' demo mode hide message contents? Option in settings.
