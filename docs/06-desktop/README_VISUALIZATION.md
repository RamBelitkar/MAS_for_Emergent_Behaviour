# Visualisation

**Status:** In progress (M5: town map, line chart, relationship graph; M7: pixel town renderer, observer small multiples and society graph. Stacked area, Lorenz, depth chart and evidence chain are still to come.)

## 1. Purpose and scope

Which visual forms are used for population, economy, relationships, networks, time and patterns, and the rules that keep them readable and honest. Applies to both dashboards and to figures in reports (static versions generated with matplotlib from the same data).

## 2. Principles

1. **2D first.** No 3D until the simulation core is proven (from [README_ARCHITECTURE_ELECTRON](../01-project/README_ARCHITECTURE_ELECTRON.md) §4). 3D only if it adds research value.
2. **One chart, one question.** Each chart answers a named question ("Is wealth concentrating?").
3. **Show uncertainty.** Metric lines carry CIs when available; detector outputs show confidence.
4. **Same colours mean the same thing everywhere** (town colours, resource colours, event-type colours) — defined in [README_DESIGN_SYSTEM](README_DESIGN_SYSTEM.md).
5. **Truthful axes.** Start at zero for counts/amounts; label units (ticks, coins).
6. **Accessible.** Colour-blind-safe palettes; do not rely on colour alone (shape/labels too).

## 3. Visual catalogue

| Subject | Form | Notes |
|---|---|---|
| Town map | node-link map on fixed layout (locations from world template), agents as small dots at locations, animated movement along edges | SVG for ≤ 50 agents; Canvas if more |
| Population | stacked area of agent status over time; small bars for needs distribution | |
| Agent needs | horizontal bars 0–1 with threshold markers | |
| Resource levels | line per node; capacity as dashed line | |
| Prices | line per resource with trade-volume bars below | |
| Order book | depth chart (bids/asks) | |
| Wealth distribution | Lorenz curve + Gini value; histogram | Lorenz is the standard for inequality |
| Concentration over time | line of Gini / HHI with threshold bands | |
| Relationships / networks | force-directed graph (seeded layout, stable between updates); edge type selector; node size = metric (degree, wealth); community colours | time slider; fade old edges |
| Society | towns as large nodes, cross-town edges | |
| Opinions | stacked area of stance shares per topic over time; entropy line | |
| Strategies | stacked area of strategy cluster shares | |
| Institutions | timeline bars (founded → dissolved), member count | |
| Governance | proposal swimlane (open → decided), vote tallies | |
| Events | timeline list + density strip (events per tick per type) | |
| Pattern evidence | event chain as vertical narrative + highlighted sub-graph | |
| Predictions | probability line with alarm threshold and actual event marker | |
| Model/system | latency percentile lines, queue length | |

## 4. Libraries (renderer)

- Charts: a React SVG chart library (e.g. Recharts or visx) — decide in M5 with a quick prototype for performance at 2 updates/s.
- Graphs: a force-directed graph component (e.g. `react-force-graph-2d` or Sigma.js with Graphology) — Graphology also lets the renderer compute simple layout metrics.
- Map: custom SVG/Canvas component.

Static report figures: matplotlib (same colour tokens exported to a Python module).

## 5. Performance rules

- Throttle redraws to ≤ 2 per second for charts, 30 fps for map animation.
- Downsample long series (LTTB) for display; full data in tooltips/export.
- Graph layouts run in a Web Worker.

## 6. Implementation notes

`apps/desktop/renderer/src/components/viz/` — `LineChart`, `StackedArea`, `Lorenz`, `DepthChart`, `ForceGraph`, `TownMap`, `Timeline`, `EvidenceChain`. `analysis/figures.py` for static equivalents.

M5: plain SVG, no chart library. `TownMap` (locations at their layout coordinates, roads, agents as dots around their location, hover details, click to select), `LineChart` (2 px lines, one y-axis, crosshair + tooltip, legend for ≥ 2 series, end labels for ≤ 4, table view), `ForceGraph` (spring layout seeded from the previous positions, recomputed at most once per second, edge width = interaction count, selection highlight). `StackedArea`, `Lorenz`, `DepthChart`, `EvidenceChain` belong to the observer dashboard.

M7 (observer, `prototype/frontend/src/charts.tsx`): `LineChart` small multiples (one line per town plus society, fixed town colours, legend, crosshair tooltip) and a `ForceGraph` of the cross-town interaction network (colour = town; solid = trade/gift, dashed = messages only, red = mostly theft; hover highlights neighbours). Chart colours are the dark-mode series steps, validated on the pixel panel surface `#2b1d16`: all six checks pass.

## 7. Acceptance criteria

- Each chart in the catalogue has a component with a story/demo using fixture data.
- Colour palette passes a colour-blindness simulation check.

## 8. Pixel town renderer

Decided in M7 (the open question below): the user asked for a pixel-art town like their mock-up. It is a separate component, never used for analysis.

- `apps/desktop/renderer/src/pixel/`: `renderer.ts` (class `PixelTown`: camera, pan and zoom, walkers, bubbles, light, weather, name plates, minimap), `terrain.ts` (static layer: ground by season, river, L-shaped roads with bridges, buildings by location kind and resource, trees; drawn once per map and season into an offscreen canvas), `sprites.ts` (procedural people from a hash of the agent id plus role hats and shirts; 7×7 icons), `feed.ts` (event → plain sentence and bubble), `scene.ts` (input type), `palette.ts`.
- Framework-free canvas code with no imports outside the folder, so the observer dashboard reuses it unchanged (`@pixel` alias).
- Input is a `Scene` (locations, roads, nodes, agents, structures, time of day, season, weather, plate labels). Output is pixels only: the renderer never reports state back.
- Crisp pixels: native resolution 16 px per tile, `imageSmoothingEnabled = false`, integer pixel rects; text plates in screen space at a constant size.
- Performance: the static layer is one `drawImage`. Per frame it draws agents, bubbles, smoke and particles at display refresh. Sprites are cached per look, direction and frame.

## 9. Open questions

- ~~Whether a pixel-art style town view is wanted for demos~~: yes, see §8.
