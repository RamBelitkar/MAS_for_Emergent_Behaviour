# Design System

**Status:** In progress (M5: tokens, light/dark themes and the town-mode components; M7: pixel town theme, §9)

## 1. Purpose and scope

Shared visual language for the desktop app: design tokens, components, layouts and writing style. Keeps the town and observer modes consistent and makes new screens quick to build.

## 2. Tokens

Defined once in `apps/desktop/renderer/src/styles/tokens.css` (CSS variables) and exported to `analysis/style.py` for report figures.

| Group | Tokens |
|---|---|
| Colour – neutral | `--bg`, `--surface`, `--surface-2`, `--border`, `--text`, `--text-muted` (light and dark themes) |
| Colour – status | `--ok`, `--warn`, `--error`, `--info`, `--paused` |
| Colour – categorical | `--cat-1` … `--cat-8` (colour-blind-safe set, e.g. Okabe–Ito) used for towns, then for categories |
| Colour – resources | `--res-food`, `--res-wood`, `--res-stone`, `--res-herbs`, `--res-tools`, `--res-coins` |
| Colour – sequential/diverging | for heat maps and Lorenz fills |
| Type | `--font-sans` (system UI), `--font-mono`; sizes 12/14/16/20/24; weights 400/600 |
| Space | 4-pt scale: 4, 8, 12, 16, 24, 32 |
| Radius | 4, 8 |
| Elevation | 0, 1 (cards), 2 (popovers) |
| Motion | 150 ms ease-out for UI; map animation tied to tick duration |

Town colours are assigned by sorted `town_id` (`town-a` → `--cat-1`) and never reused for other meanings on the same screen.

## 3. Components

| Component | Use |
|---|---|
| `AppShell` | header + sidebar navigation + content |
| `RunHeader` | run id, tick, time, run state, control buttons |
| `StatusDot` / `Badge` | run, peer, model, agent status |
| `StatTile` | one number with label, change arrow and sparkline |
| `Card` / `Panel` | grouped content with title and actions |
| `DataTable` | sortable, filterable, virtualised rows |
| `Tabs`, `SegmentedControl`, `Select`, `Slider` (time) | |
| `NeedsBar`, `InventoryList`, `TraitChips` | agent details |
| `EventRow` / `EventDetail` | timeline items with type colour and causes |
| `MessageBubble` | agent messages; plain text only; channel and privacy label |
| `EmptyState`, `ErrorBanner`, `LoadingSkeleton` | |
| `ConfirmDialog` | stop run, quit with running town |
| Viz components | see [README_VISUALIZATION](README_VISUALIZATION.md) |

Built with React + CSS modules (or Tailwind with the tokens); headless primitives (e.g. Radix) for accessible menus/dialogs/tabs.

## 4. Layouts

- **Town mode**: map left (60%), side panels right, tabs bottom ([README_TOWN_DASHBOARD](README_TOWN_DASHBOARD.md) §2).
- **Observer mode**: sidebar navigation (Overview, Metrics, Patterns, Agents, Networks, Predictions, Experiments, System); content uses a 12-column grid.
- Minimum window 1280×800; content reflows, tables scroll.

## 5. Writing style in the UI

- Plain words: "Paused", "Town B unreachable", not codes.
- Times in ticks with in-world time next to them ("Tick 412 · Day 17, evening").
- Agent-generated text always in a distinct style (message bubble / quote) and labelled as written by the agent.
- Research terms as defined in [README_GLOSSARY](../01-project/README_GLOSSARY.md).
- Patterns are "candidate patterns" until confirmed; never "the town is colluding".

## 6. Accessibility

Keyboard navigation for all controls; visible focus; contrast ≥ 4.5:1 for text; charts with text alternatives (value tables on demand).

## 7. Implementation notes

`apps/desktop/renderer/src/styles/` (tokens, themes), `src/components/` (library), Storybook (or Ladle) for component demos with fixture data.

M5: `styles/tokens.css` is the only file with raw colours (checked by `npm run check:tokens`, which also forbids `innerHTML`). Categorical series use a validated 8-slot palette with separate light and dark steps (each checked against its own surface for lightness band, chroma, colour-blind separation and contrast); status colours (good, warning, serious, critical) are reserved for state and always come with a label. Components so far: `StatusDot`, `Badge`, `Panel`, `Tabs`, `NeedsBar`, `ErrorBanner`, `EmptyState`, `ConfirmDialog` in `components/ui.tsx`. No Storybook yet.

## 8. Acceptance criteria

- All screens use only tokens (lint rule against raw colour values).
- Light and dark themes both pass contrast checks.

## 9. Pixel town theme

The pixel view in the town app and the whole observer dashboard use a warm "game HUD" theme, after the user's mock-up:

- **HUD tokens** (`--px-*` in `tokens.css`): dark wood panels (`--px-panel`, `--px-panel-2`, `--px-inset`), a double bevelled frame (`--px-edge`, `--px-edge-hi`), cream ink (`--px-ink`, `--px-ink-2`), gold titles (`--px-gold`), meter tracks and fills. One theme in both light and dark mode, so it matches the map. Monospace type, upper-case panel titles, square buttons.
- **Map palette** (`renderer/src/pixel/palette.ts`): grass per season, water, roads, building materials, roofs, people, icons, light overlays. The map is an illustration, not data colour, so this file is the **only exemption** from the raw-colour rule in `scripts/check-tokens.mjs`. Marks that carry state on the map (selection, status) reuse the status colours.
- **Data on the HUD** still follows the rest of this document. Status is shown with a dot plus a label, never colour alone; meters have a numeric label; chart series use the validated categorical steps; agent text is plain text.
- The observer dashboard has its own `prototype/frontend/src/tokens.css` with the same `--px-*` values, the dark series steps and the status colours, and its own copy of the token check.

## 10. Open questions

- Dark theme as default for lab screens? Proposed: follow OS setting.
