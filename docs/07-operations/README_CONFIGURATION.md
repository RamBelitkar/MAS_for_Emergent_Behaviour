# Configuration

**Status:** Design

## 1. Purpose and scope

All behaviour that changes between runs is set in configuration files, never in code. This document defines the file layout, every top-level section, how files are combined, validated and hashed, and how they are recorded for reproducibility.

## 2. Layout

```text
configs/
  simulation/default.yaml        # clock, events, logging, scheduler defaults
  towns/town-a.yaml              # one file per town
  agents/populations/*.yaml      # population generators (counts, trait distributions)
  agents/individuals/*.yaml      # optional hand-written agents
  model_profiles/*.yaml          # one file per model profile
  worlds/*.yaml                  # map + resources + rules templates
  network/*.yaml                 # peers, topology, security
  observer/default.yaml
  experiments/*.yaml             # experiment manifests (conditions + repeats)
```

All files are YAML. Each is loaded into a pydantic model in `mas/contracts/config/`. Unknown keys are an error (no silent typos).

## 3. Combining files

Order of precedence (later wins):

1. Built-in defaults in the pydantic models.
2. `configs/simulation/default.yaml`.
3. The world template named by the town.
4. The town file.
5. The experiment condition's `overrides` (dotted paths, e.g. `towns.town-a.economy.theft_enabled: false`).
6. Command-line `--set key=value` (development only; recorded in the manifest).

The fully resolved configuration is written to `runs/<simulation_id>/resolved_config.yaml` at run start, together with its SHA-256 hash. That file, not the sources, is what reproduces the run.

## 4. Sections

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
    starting_currency: 20
    theft_enabled: false
    market_enabled: true
  institutions: { enabled: true }
  governance: { enabled: true, preset_institutions: [] }   # baseline: none preset
```

### 4.3 population and agents
```yaml
population:
  count: 12
  name_pool: names/en_neutral.txt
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
    strategy: weighted          # single | weighted | per_role | explicit
    weights: { llama-8b: 0.5, qwen-7b: 0.5 }
  memory: { profile: default }
  agent_kind: llm               # llm | mock
```
Individual agents can be listed explicitly with all fields fixed; useful for calibration scenarios.

### 4.4 model profiles
```yaml
model_profile:
  id: qwen-7b
  provider: ollama              # ollama | openai_compat | anthropic | mock
  endpoint: http://127.0.0.1:11434
  model: qwen2.5:7b-instruct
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
  topology: full_mesh           # or explicit edge list
  tls: { cert: keys/town-a.crt, key: keys/town-a.key }
  identity_key: keys/town-a.ed25519
  observer: { url: wss://192.168.1.20:8301, public_key: "ed25519:..." }
  fault_injection: { enabled: false, drop: 0.0, duplicate: 0.0, delay_ms: [0, 0] }
```

### 4.6 observer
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
  hypothesis_ref: H2
  base: { simulation: simulation/default.yaml, towns: [towns/town-a.yaml, towns/town-b.yaml, towns/town-c.yaml] }
  conditions:
    - id: isolated
      overrides: { network.topology: none }
    - id: connected
      overrides: { network.topology: full_mesh }
  repeats: 5
  seeds: { strategy: sequential, start: 1000 }
```

## 5. Validation and hashing

- `python -m mas.config check <files>` validates and prints the resolved config.
- Cross-file checks: every referenced model profile exists, town IDs are unique, peer lists are symmetric for the chosen topology, ports do not clash on one host.
- Hash = SHA-256 of the canonical JSON of the resolved config (sorted keys). Stored in `run.started` and in every manifest.

## 6. Secrets

API keys and private keys are never placed in config files. Configs reference environment variables (`api_key_env: ANTHROPIC_API_KEY`) or key file paths under `keys/`, which is git-ignored. Resolved configs written to disk show `***` for secrets.

## 7. Implementation notes

- `mas/contracts/config/*.py` — pydantic models.
- `mas/config/loader.py` — load, merge, override, validate, hash.
- `mas/config/cli.py` — `check`, `resolve`, `diff` (compare two resolved configs).

## 8. Acceptance criteria

- A typo in any key fails validation with the file and line.
- The same sources always resolve to the same hash.
- `diff` between two conditions shows exactly the overrides.

## 9. Open questions

- Whether to allow per-agent overrides inside an experiment condition (useful for planted scenarios; risky for clarity).
