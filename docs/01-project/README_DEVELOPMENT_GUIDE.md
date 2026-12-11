# Development Guide

**Status:** In progress (setup and checks implemented in M1)

## 1. Purpose and scope

How to work on the code: repository layout, setup, workflow, coding conventions, documentation rules and contribution steps.

## 2. Repository layout

```text
README.md              project overview + documentation index
docs/                  all design documents (this folder)
mas/                   Python package (simulation core, network, observer, experiments)
apps/desktop/          Electron + React desktop app
configs/               YAML configurations
tests/                 Python tests
analysis/              notebooks and report scripts
deploy/                service templates, scripts
prototype/             observer station (M7): observer/, frontend/, electron/, configs/, tests/
prototype/legacy/      first prototype — reference only, not modified
```

## 3. Setup

```bash
python3.11 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pre-commit install
scripts/check.sh                                   # ruff, mypy, pytest, schema export, config check
(cd apps/desktop && npm install)                   # town app; also apps/desktop/node_modules/.bin/electron for the observer shell
(cd prototype/frontend && npm install && npm run build)   # observer dashboard, served by python -m observer
```

Useful commands (available from M1):

```bash
.venv/bin/python -m mas.config check configs/experiments/dev-smoke.yaml      # validate + society checks
.venv/bin/python -m mas.config resolve configs/towns/town-a.yaml             # merged config + hash
.venv/bin/python -m mas.config diff configs/experiments/dev-smoke.yaml isolated connected
.venv/bin/python -m mas.contracts export-schema --out build/json-schema      # JSON Schema for the UI
.venv/bin/python -m mas.town --config configs/towns/town-a.yaml --tick-ms 0 --max-ticks 500   # M2: headless town
.venv/bin/python -m mas.town --config configs/towns/town-a.yaml --verify   # replay check of the stored run
.venv/bin/python -m mas.town --config configs/towns/town-a.yaml --report   # decisions, model telemetry, memory
.venv/bin/python -m mas.town --config configs/towns/town-a.yaml --set population.agent_kind=llm \
    --set clock.mode=lockstep --db data/dry.sqlite --max-ticks 200 --tick-ms 0         # M3 pipeline, mock model
.venv/bin/python -m mas.town --config configs/towns/town-a-llm.yaml --max-ticks 200   # M3: real model (Ollama)
.venv/bin/python -m mas.agents.sensitivity --profile qwen3-4b --repeats 10           # trait sensitivity table
.venv/bin/python -m pytest -m llm -s tests/integration/test_llm_live.py             # live M3 gate (GPU PC)
```

Later milestones add `cd apps/desktop && npm ci` (M5) and `python -m mas.dev up` for several towns (M6). `uv` may be used instead of pip; the project only needs Python 3.11+.

## 4. Workflow

- `main` is always working. Work on branches: `feat/<topic>`, `fix/<topic>`, `docs/<topic>`, `exp/<experiment-id>`.
- Small pull requests (one milestone task each). Each PR: description, linked doc section, tests.
- Merge only when `scripts/check.sh` passes ([README_TESTING](../07-operations/README_TESTING.md)).
- Experiments run only from a tagged commit (`exp-<id>-v1`); no code changes during an experiment.

### Commit messages
`<area>: <what changed>` in the imperative, e.g. `world: add market order expiry`, `docs: define conformity index`. Areas: `world`, `agents`, `models`, `town`, `net`, `observer`, `experiments`, `storage`, `desktop`, `docs`, `tests`, `deploy`.

## 5. Python conventions

- Python 3.11+, full type hints; `mypy --strict` for `mas/contracts`, `mas/world`, `mas/net`; standard mypy elsewhere.
- Formatting and lint: `ruff format`, `ruff check` (includes isort, pyupgrade, bugbear).
- Data shapes are pydantic models in `mas/contracts`; no untyped dicts crossing module boundaries.
- Async: asyncio throughout services; no blocking calls in the event loop (use `asyncio.to_thread` for CPU work).
- Randomness only via seeded generators passed in (`rng: np.random.Generator`); never module-level random.
- Deterministic iteration: sort keys before iterating where order affects results.
- No outcome words in prompts or pools (see §8).
- Module boundaries: `world` must not import `agents`; `agents` talks to `world` only through proposals/outcomes; `observer` imports only `contracts`.

## 6. TypeScript conventions

- TypeScript strict, ESLint + Prettier.
- Types for API data generated from JSON Schema (`npm run gen:types`); never hand-written duplicates.
- No Node APIs in renderer; preload exposes a typed API.
- Components use design tokens only ([README_DESIGN_SYSTEM](../06-desktop/README_DESIGN_SYSTEM.md)).

## 7. Documentation rules

- Each component has its document in `docs/`. Code changes that change behaviour update the document in the same PR.
- Every document keeps the **Status** line current: `Design` → `In progress` → `Implemented`.
- Document template: Status, Purpose and scope, Concepts, Design, Data contracts, Config keys, Events, Interfaces, Implementation notes, Acceptance criteria, Open questions.
- New terms go into [README_GLOSSARY](README_GLOSSARY.md); new event types into [README_EVENT_PROTOCOL](../04-network/README_EVENT_PROTOCOL.md).
- JSON examples: fence a **complete contract example** as ` ```json ` — a test extracts these and validates them against `mas/contracts`, so they must use real ID formats and no placeholders. Fence a **sketch** (with `…`, `|` alternatives or `//` comments) or non-contract data (app settings, log lines) as ` ```jsonc ` — not checked. The two original design docs ([README_ARCHITECTURE_ELECTRON](README_ARCHITECTURE_ELECTRON.md), [README_AGENT_ROLES_AND_WORKING](../02-agents/README_AGENT_ROLES_AND_WORKING.md)) are kept unchanged and excluded from the check.

## 8. Research-safety rules for contributors

1. Never put a group outcome into prompts, traits, pools, roles or default rules.
2. Never let model output write state directly.
3. Never store chain-of-thought.
4. Never send observer results to towns outside the mitigation engine.
5. Any change to prompts, metrics or detectors bumps their version string.

## 9. Adding things (checklists)

**New action**: action class in `mas/world/actions/` → schema in contracts → row in [README_WORLD_ENGINE](../03-world/README_WORLD_ENGINE.md) §3 → events in the catalogue → tests for valid case and each rejection → mock agent support.

**New event type**: pydantic payload → catalogue row → observer views if needed → schema version 1.

**New metric/detector**: formula in [README_EMERGENCE_METRICS](../05-research/README_EMERGENCE_METRICS.md) → module → unit test with hand-computed values → calibration scenario if a detector.

**New model provider**: adapter implementing `ModelAdapter` → fake server tests → profile example.

## 10. Milestone plan

Implementation follows milestones M1–M8 summarised in the root [README](../../README.md#roadmap).
