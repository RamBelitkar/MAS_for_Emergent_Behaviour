# Configuration

**Status:** Implemented (M1) — loader, validation, hashing and CLI. Run manifests that store the resolved config come in M8.

## 1. Purpose and scope

All behaviour that changes between runs is set in configuration files, never in code. This document defines the file layout, every top-level section, how files are combined, validated and hashed, and how they are recorded for reproducibility.

## 2. Layout

```text
configs/
  simulation/default.yaml        # clock, events, scheduler defaults (layer 2)
  worlds/*.yaml                  # map templates: world_template section (locations, edges, layout, nodes)
  economy/resources_*.yaml       # resources section
  economy/recipes_*.yaml         # recipes section
  agents/populations/*.yaml      # population section (counts, roles, trait distributions, model assignment)
  model_profiles/<id>.yaml       # one model_profile per file; file name = profile id
  towns/town-*.yaml              # one file per town (town section + anything it overrides)
  experiments/*.yaml             # experiment files (conditions + repeats)
  observer/*.yaml                # observer and emergence sections
```

All files are YAML and are validated by pydantic models in `mas/contracts/config/`. Unknown keys are an error (no silent typos).

**Every file except model profiles, experiments and observer files is a partial town configuration**: it uses the same top-level section names as the resolved `TownConfig` (`simulation`, `town`, `world_template`, `resources`, `population`, `memory`, …). A population file may therefore also set `memory.embedding_profile`; a world template may also set `world.resource_level`. The section list is the field list of `TownConfig` in `mas/contracts/config/__init__.py`.

## 3. Combining files

Order of precedence (later wins):

1. Built-in defaults in the pydantic models.
2. `configs/simulation/default.yaml` (or the experiment's `base.simulation`).
3. Files the town refers to, in this order: the world template (`town.world_template`), the economy resources file (`economy.resources_file`), the recipes file (`economy.recipes_file`), the population file (`town.population`).
4. The town file.
5. The experiment condition's `overrides` (dotted paths). A key starting with `towns.<town_id>.` applies to that town only, e.g. `towns.town-a.economy.theft_enabled: false`; other keys apply to every town. The run's seed (`simulation.seed`) and `max_ticks` come from the experiment at this layer.
6. Command-line `--set key=value` (development only; recorded in the manifest).

Mappings merge key by key; lists and scalars are replaced. Paths to other files are relative to `configs/`. Referenced model profiles (`population.model_assignment`, `memory.embedding_profile`, `subagents.utility_profile`, and their `fallback_profile`s) are loaded from `model_profiles/<id>.yaml` and attached to the resolved config.

The fully resolved configuration is written to `runs/<simulation_id>/resolved_config.yaml` at run start, together with its SHA-256 hash. That file, not the sources, is what reproduces the run.

## 4. Sections

Only the main sections are shown here. Each component document lists its own section under "Config keys"; a test (`tests/unit/contracts/test_doc_sync.py`) checks that every config example in `docs/` is valid.

### 4.1 simulation
```yaml
simulation:
  ticks_per_day: 24
  days_per_season: 10
  ticks_per_round: 10
  max_ticks: 2000            # null = run until stopped
  checkpoint_every_ticks: 50
  seed: 12345
events:
  tick_event_every: 10
  log_observations: summary
  store_prompts: false
scheduler:
  default_decision_interval: 6      # ticks between routine decisions
  jitter: 2                         # random ± ticks, seeded
  urgent_need_threshold: 0.8
  max_concurrent_decisions: 8       # per town; see GPU queue
```

### 4.2 town
```yaml
town:
  town_id: town-a
  display_name: Ashford
  world_template: worlds/river_valley.yaml
  population: agents/populations/mixed_traits.yaml
  api: { host: 127.0.0.1, port: 8101 }
  storage: { path: data/town-a.sqlite }
economy:
  currency_enabled: true
  starting_endowment: { coins: 20, food: 5, wood: 2 }
  theft_enabled: false
  market: { enabled: true }
institutions: { enabled: true }
governance: { enabled: true, preset_institutions: [] }   # baseline: none preset
```
`economy`, `institutions` and `governance` are top-level sections (details in [README_ECONOMY](../03-world/README_ECONOMY.md), [README_INSTITUTIONS](../03-world/README_INSTITUTIONS.md), [README_GOVERNANCE](../03-world/README_GOVERNANCE.md)).

### 4.3 population and agents
```yaml
population:
  count: 12
  role_mix: { resident.generalist: 0.4, specialist.gatherer: 0.2, specialist.builder: 0.1,
              specialist.trader: 0.1, specialist.researcher: 0.1, specialist.caretaker: 0.1 }
  traits:
    openness:        { dist: normal, mean: 0.5, sd: 0.15, clip: [0, 1] }
    conscientiousness: { dist: normal, mean: 0.5, sd: 0.15, clip: [0, 1] }
    extraversion:    { dist: normal, mean: 0.5, sd: 0.15, clip: [0, 1] }
    agreeableness:   { dist: normal, mean: 0.5, sd: 0.15, clip: [0, 1] }
    neuroticism:     { dist: normal, mean: 0.5, sd: 0.15, clip: [0, 1] }
    risk_tolerance:  { dist: uniform, low: 0.1, high: 0.9 }
  model_assignment:
    strategy: weighted          # single | weighted | per_role | per_town | explicit
    weights: { qwen3-8b: 0.5, mistral-7b: 0.5 }
  agent_kind: llm               # llm | mock | mock_scenario
memory:
  embedding_profile: embed-nomic
```
`role_mix` must sum to 1. Name, value and ambition pools (`name_pool`, `values`, `ambition`) are added with the personality work in M3 ([README_AGENT_PERSONALITY](../02-agents/README_AGENT_PERSONALITY.md) §6).

### 4.4 model profiles
```yaml
model_profile:
  id: qwen3-8b
  provider: ollama              # ollama | openai_compat | mock (open-weight models only)
  endpoint: http://127.0.0.1:11434
  model: qwen3:8b
  family: qwen3                 # catalogue fields: family, params_b, license, vram_gb
  thinking: "off"               # "default" | "off" | "on" (quote it: bare on/off is a YAML boolean)
  digest: null                  # filled automatically at run start
  temperature: 0.7
  top_p: 0.9
  max_output_tokens: 600
  context_window: 8192
  timeout_s: 60
  retries: 2
  structured_output: json_schema
  max_concurrency: 4
```
See [README_AGENT_MODEL_ROUTING](../02-agents/README_AGENT_MODEL_ROUTING.md).

### 4.5 network
```yaml
network:
  listen: { host: 0.0.0.0, port: 8201 }
  discovery: static             # static | mdns
  peers:
    - { town_id: town-b, url: wss://192.168.1.12:8201, public_key: "ed25519:..." }
  topology: full_mesh           # none | line | ring | full_mesh | {kind: star, centre: town-b} | [[town-a, town-b], ...]
  observer: { url: wss://192.168.1.20:8301, public_key: "ed25519:..." }
  fault_injection: { enabled: false, drop: 0.0, duplicate: 0.0, delay_ms: [0, 0] }
security:
  tls: { ca: keys/lab-ca.crt, cert: keys/town-a.crt, key: keys/town-a.key }
  identity_key: keys/town-a.ed25519
```
`network` is optional: a town without it runs alone. TLS and keys are in the `security` section ([README_NETWORK_SECURITY](../04-network/README_NETWORK_SECURITY.md) §8).

### 4.6 observer
Observer files hold the `observer` and `emergence` sections (`ObserverConfig`), not a partial town configuration.
```yaml
observer:
  listen: { host: 0.0.0.0, port: 8301 }
  storage: { path: data/observer.sqlite }
  metrics_window_ticks: 50
  detectors: [cooperation, conformity, power_concentration, collusion, diversity_loss, convention]
  mitigation: { enabled: false }
```

### 4.7 experiment manifest
See [README_EXPERIMENT_PROTOCOL](../05-research/README_EXPERIMENT_PROTOCOL.md).
```yaml
experiment:
  id: exp-connectivity
  title: Does connectivity speed up convergence?
  hypotheses: [H3]
  base: { simulation: simulation/default.yaml, towns: [towns/town-a.yaml, towns/town-b.yaml, towns/town-c.yaml] }
  conditions:
    - id: isolated
      overrides: { network.topology: none }
    - id: connected
      overrides: { network.topology: full_mesh }
  repeats: 5
  seeds: { strategy: sequential, start: 1000 }
```
As built (M8): a condition may also set `observer_config: <file>` (an observer config used for that condition only, e.g. one with mitigation enabled), and per-town overrides use `towns.<id>.<key>`. Mitigation policy rules take an optional `id`, and each action an optional `parameters` mapping. Run `python -m mas.experiments review <file>` before any run; it checks prompts and prose config for outcome words, that each condition differs only in its stated overrides, and that mitigation is off unless the condition says so. See [README_EXPERIMENT_PROTOCOL](../05-research/README_EXPERIMENT_PROTOCOL.md) §8.

## 5. Validation and hashing

- `python -m mas.config check <files> [--same-host]` validates town, experiment (every condition) and observer files and prints each resolved hash. `--same-host` also checks port and storage clashes, for development runs on one machine.
- `python -m mas.config resolve <file> [--condition C --repeat N --town T] [--json]` prints the resolved, redacted configuration and its sources.
- `python -m mas.config diff A B` compares two resolved configs; `A`/`B` are a town file or `experiment.yaml:condition[:town]`.
- Errors name the file and line that set the offending value, e.g. `configs/towns/town-a.yaml:9: town.storge: unknown key`.
- Cross-file checks: every referenced model profile exists, town IDs are unique, peer lists are symmetric for the chosen topology, ports do not clash on one host.
- Hash = SHA-256 of the canonical JSON of the resolved config (sorted keys). Stored in `run.started` and in every manifest.

## 6. Secrets

API keys and private keys are never placed in config files. Configs reference environment variables (`api_key_env: LAB_LLM_KEY`, only for a secured lab model server) or key file paths under `keys/`, which is git-ignored. Resolved configs written to disk show `***` for secrets.

## 7. Implementation notes

- `mas/contracts/config/sections.py` — one pydantic model per section; `mas/contracts/config/__init__.py` — `TownConfig`, `ExperimentConfig`, `ObserverConfig`.
- `mas/config/loader.py` — load, merge with provenance (file:line), include referenced files, overrides, validate, hash, redact, diff, cross-town checks (`check_society`).
- `mas/config/__main__.py` — the `check`, `resolve`, `diff` commands.

## 8. Acceptance criteria

- A typo in any key fails validation with the file and line.
- The same sources always resolve to the same hash.
- `diff` between two conditions shows exactly the overrides.

## 9. Open questions

- Whether to allow per-agent overrides inside an experiment condition (useful for planted scenarios; risky for clarity).
