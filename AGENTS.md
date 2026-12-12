# Project AI Guardrails — MAS for Emergent Behaviour

These rules govern **all AI assistants and contributors** working in this repository. Every rule below is derived from [README.md](README.md) and the design specifications in [docs/](docs/).

---

## 1. Strict Project Scope (No Out-of-Scope Work)

1. **Stay strictly oriented to this project.** Only plan, design, edit, or suggest code, configs, tests, and docs that belong to **MAS for Emergent Behaviour** as defined in [README.md](README.md) and [docs/](docs/).
2. **Do not invent unrequested features or detours.** Do not add unrelated tools, services, frameworks, UI screens, or speculative abstractions outside the documented architecture (`mas/`, `apps/desktop/`, `configs/`, `tests/`, `analysis/`, `deploy/`, and the observer station in `prototype/`).
3. **If a request conflicts with `docs/` or goes beyond project scope**, stop and ask the user for clarification or propose a `docs/` update before writing code.
4. **`prototype/` is the observer station (M7); `prototype/legacy/` is frozen.** By the user's decision (M7), `prototype/` holds the monitoring phase: `observer/` (Python), `frontend/` (dashboard), `electron/` (shell), `configs/`, `tests/`. The observer there imports only `mas.contracts` and stays passive: interventions (M8 mitigation engine) are an experimental condition, off by default, and reach a town only with a double opt-in (observer `mitigation.enabled` and the town's `mitigation.allowed_types`). The first single-world prototype was moved unchanged to `prototype/legacy/` and must not be modified ([README_DEVELOPMENT_GUIDE.md](docs/01-project/README_DEVELOPMENT_GUIDE.md)).

---

## 2. Docs-First & Milestone Discipline

1. **`docs/` is the single source of truth.** Read the relevant spec in `docs/01-project/` through `docs/07-operations/` before implementing or changing a component.
2. **Keep docs and code synchronized.** Any code change that alters behaviour must update the corresponding `docs/` file in the same change and keep its `**Status:**` (`Design` → `In progress` → `Implemented`) accurate.
3. **Register new terms and events.** New domain terms belong in [README_GLOSSARY.md](docs/01-project/README_GLOSSARY.md); new event types belong in [README_EVENT_PROTOCOL.md](docs/04-network/README_EVENT_PROTOCOL.md).
4. **Follow the milestone order (M1–M8)** defined in [README.md](README.md#roadmap). Do not build later-milestone features on top of unverified earlier-milestone contracts.
5. **JSON examples in `docs/`:** blocks fenced as ` ```json ` are complete contract examples and must validate against `mas/contracts`; blocks fenced as ` ```jsonc ` are sketches (placeholders, alternatives, comments) or non-contract data and are not checked. The two original design docs are excluded.

---

## 3. Hard Architectural & Ownership Invariants

From [README_ARCHITECTURE.md](docs/01-project/README_ARCHITECTURE.md) and [README_WORLD_ENGINE.md](docs/03-world/README_WORLD_ENGINE.md):

1. **The LLM never writes objective state.** Agents only emit structured action proposals; the World Engine (`mas/world/`) validates and applies them atomically.
2. **Single writer per state domain:**
   - Objective world state → written **only** by `mas/world/`.
   - Subjective agent state (beliefs, goals, memories, assessments) → written **only** by `mas/agents/` from schema-validated model output.
3. **Event-sourced atomicity:** Every state change must emit its corresponding event(s) in the **same SQLite transaction**. Events are immutable; corrections use compensating actions (`world.compensation_applied`), never in-place edits.
4. **Strict module boundaries:**
   - `mas/world/` must **never** import `mas/agents/`.
   - `mas/agents/` communicates with `mas/world/` **only** via proposals and outcomes.
   - `mas/observer/` imports **only** `mas/contracts/` (never `mas/world/` or `mas/agents/`).
   - `mas/experiments/` (manifests, runner, review, statistics, report) starts towns and the observer as separate processes; it never imports `prototype/`. `mas/datasets/` reads exported files only.
   - Interventions change the world only through `mas/world/mitigation.py` (actor `mitigation`), called by the town's mitigation handler.
5. **Town autonomy:** Each town is authoritative for its own state; peer towns communicate via signed requests and never write another town's state directly.
6. **Electron holds no simulation state or logic.** `apps/desktop/` only renders data from the local service (`127.0.0.1` HTTP/WebSocket) and sends operator commands. Closing the desktop window must not stop a running town.

---

## 4. Research-Safety & Scientific Integrity Guardrails

From [README_DEVELOPMENT_GUIDE.md](docs/01-project/README_DEVELOPMENT_GUIDE.md) §8, [README_RESEARCH_OBJECTIVES.md](docs/01-project/README_RESEARCH_OBJECTIVES.md), [README_OBSERVER_SYSTEM.md](docs/05-research/README_OBSERVER_SYSTEM.md), and [README_MITIGATION_ENGINE.md](docs/05-research/README_MITIGATION_ENGINE.md):

1. **Zero outcome leakage:** Never put group-level outcome words (e.g., cooperation, division of labour, conformity, collusion, monopoly, inequality) into agent prompts, trait pools, roles, or default world rules.
2. **Never store chain-of-thought.**
3. **Observer passivity:** In baseline runs, no data may flow from the observer to towns except ingestion acks and resend requests. Never send observer analysis to towns outside the Mitigation Engine.
4. **Mitigation is off by default and world-only:**
   - Requires double opt-in (`observer.mitigation.enabled: true` in manifest **and** explicit allowance in the town config).
   - Interventions act **only through the world** (information, resources, rules, connectivity) — never by editing agents' memories, beliefs, prompts, or goals.
   - Every intervention must emit `mitigation.intervention_applied` with actor `mitigation`.
5. **Version every measurement/prompt change:** Any change to prompt templates, metrics, or detectors must bump its version string.
6. **No code changes during experiments:** Experiments run only from tagged commits (`exp-<id>-v1`).

---

## 5. Determinism, Code & Stack Conventions

From [README_DEVELOPMENT_GUIDE.md](docs/01-project/README_DEVELOPMENT_GUIDE.md) §5–6:

1. **Python 3.11+ (`mas/`):**
   - Full type hints; `mypy --strict` for `mas/contracts`, `mas/world`, and `mas/net`.
   - Format and lint with `ruff format` and `ruff check`.
   - All cross-module data shapes must be `pydantic` v2 models in `mas/contracts/` — no untyped dicts crossing module boundaries.
   - Use `asyncio` throughout services; offload CPU-heavy work via `asyncio.to_thread`.
   - **Determinism:** Pass `rng: np.random.Generator` explicitly; never use module-level `random`. Sort keys before iterating wherever order affects results.
2. **TypeScript / Desktop (`apps/desktop/`):**
   - Strict TypeScript, ESLint + Prettier.
   - Generate API/IPC types from JSON Schema exported by `mas.contracts` (`npm run gen:types`); never hand-duplicate contract types.
   - Use design tokens only ([README_DESIGN_SYSTEM.md](docs/06-desktop/README_DESIGN_SYSTEM.md)).

---

## 6. Security & Trust Boundaries

From [README_ELECTRON_APP.md](docs/06-desktop/README_ELECTRON_APP.md) §5 and [README_NETWORK_SECURITY.md](docs/04-network/README_NETWORK_SECURITY.md):

1. **Electron renderer isolation:** `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`, narrow `contextBridge` preload API, strict CSP (`127.0.0.1` only), zod-validated IPC.
2. **Agent text is untrusted input:** Render agent-generated text as plain text only (never `dangerouslySetInnerHTML` or HTML/Markdown execution).
3. **Network & secrets:**
   - Local API binds to `127.0.0.1` with a per-launch bearer token.
   - Peer/observer envelopes require Ed25519 signatures over canonical JSON and TLS on LAN.
   - Never accept code, scripts, prompt templates, or file paths over the network.
   - Store API keys only in environment variables; never commit keys or log secrets.

---

## 7. Verification Gate

From [README_TESTING.md](docs/07-operations/README_TESTING.md):

1. Every behavioural change requires tests in `tests/` (or `apps/desktop/`).
2. World Engine, economy, protocols, and contracts target `>= 90%` coverage; Hypothesis property tests must preserve world invariants (no negative inventories/nodes, resource conservation, single agent location, event-state parity).
3. Do not consider a task merge-ready unless `scripts/check.sh` (ruff, mypy, pytest default markers, renderer tests) passes.

