# Agent Personality, Motivation and Behavioural Diversity

**Status:** In progress (M3: trait rendering and the trait sensitivity script; value/ambition pools, backgrounds and the saved population file are not implemented yet)

## 1. Purpose and scope

How agents come to differ from each other: stable traits, motivations (needs and values), risk tolerance, and starting knowledge. Diversity is an experimental variable (see RQ2 in [README_RESEARCH_OBJECTIVES](../01-project/README_RESEARCH_OBJECTIVES.md)), so it must be configurable, measurable and recorded.

## 2. Principles

1. **Traits shape tendencies, not outcomes.** A trait is given to the model as data ("risk tolerance: 0.8 — you are comfortable with uncertain gains"), never as an instruction to produce a group result.
2. **Model diversity ≠ agent diversity.** Different models do not automatically make different personalities; traits, knowledge and history must also differ.
3. **Traits are stable; state changes.** Traits are fixed at spawn (unless an experiment studies drift). Needs, beliefs, goals, relationships and skills change.
4. **Measured, not assumed.** Whether traits actually change behaviour is checked (§7).

## 3. Trait model

| Trait | Range | Meaning shown to the model (example at high value) | Also used by code for |
|---|---|---|---|
| openness | 0–1 | curious, tries new ideas and strangers | exploration bonus for mock agents |
| conscientiousness | 0–1 | plans ahead, keeps commitments | decision interval scaling |
| extraversion | 0–1 | seeks company and conversation | belonging need growth rate |
| agreeableness | 0–1 | values harmony, helps others | — |
| neuroticism | 0–1 | worries, reacts strongly to threats | safety need sensitivity |
| risk_tolerance | 0–1 | accepts uncertain gains | — |
| time_preference | 0–1 | prefers now over later (high) | — |
| honesty_prior | 0–1 | values telling the truth | — (only if lying is possible in the world) |

The list is configurable; experiments may use a subset. Traits are rendered into the prompt by a fixed template with short neutral descriptions at five levels (very low … very high), so wording is identical across agents.

## 4. Motivation

- **Needs** (food, rest, safety, belonging, knowledge, status): numbers 0–1 updated by world rules each tick (hunger rises, eating lowers it). Trait-dependent rates (e.g. extraversion speeds belonging growth).
- **Values** (optional, per agent): 1–3 short statements chosen from a neutral pool, e.g. "family", "independence", "fairness", "craft". Sampled, not hand-assigned to roles.
- **Ambitions** (optional): one long-term personal aim sampled from a pool ("own a workshop", "learn every recipe"). Never group-level ("unite the town").

Pools are files under `configs/agents/pools/` and are reviewed with the prompt checklist in [README_EXPERIMENT_PROTOCOL](../05-research/README_EXPERIMENT_PROTOCOL.md).

## 5. Background and starting knowledge

Each agent gets a short generated background (age band, previous occupation, one personal fact) and a different starting knowledge slice (which resource nodes it knows, which recipes, which agents it has met). Information asymmetry is a main source of diversity and of reasons to communicate.

## 6. Generation

```yaml
population:
  traits:                       # per trait: normal | uniform | beta | fixed
    openness: { dist: normal, mean: 0.5, sd: 0.15, clip: [0, 1] }
    risk_tolerance: { dist: uniform, low: 0.1, high: 0.9 }
  values: { pool: pools/values.txt, per_agent: [1, 3] }
  ambition: { pool: pools/ambitions.txt, probability: 0.6 }
  knowledge:
    known_nodes_fraction: 0.3
    known_recipes: { min: 1, max: 3 }
    initial_acquaintances: { mean: 2 }
  correlations: null            # optional trait correlation matrix
```
Generation is seeded with `(run_seed, town_id, "population")`. The generated population is saved as `runs/<id>/population_<town>.json` and its hash goes into the manifest, so a condition can reuse the exact same people with a different model mix.

## 7. Checking that personality matters

Before main experiments, a **trait sensitivity test**:
1. Put agents with identical state but extreme trait values (0.1 vs 0.9) in the same scripted situations (e.g. a risky trade offer).
2. Record decisions over 20 situations × 10 repeats per model.
3. Report effect size per trait per model.

Traits with no measurable effect for a model are reported; results that rely on them are interpreted with that in mind.

## 8. Behavioural diversity metrics (agent level)

Computed by the observer ([README_BEHAVIOUR_ANALYSIS](../05-research/README_BEHAVIOUR_ANALYSIS.md)): action-type entropy per agent, strategy cluster membership, distance between agents' action distributions. Population-level diversity is in [README_EMERGENCE_METRICS](../05-research/README_EMERGENCE_METRICS.md).

## 9. Events

`agent.spawned` includes traits, values, ambition and background (hashes in events sent to other towns; full values to the observer).

## 10. Implementation notes

- Trait sampling is in `mas/world/setup.py` (M2, part of the initial state).
- `mas/agents/personality.py` — `render_traits` with one fixed table of neutral low/high descriptions; version `personality-1` is part of the prompt version.
- `mas/agents/sensitivity.py` — `python -m mas.agents.sensitivity --profile <id> [--traits …] [--repeats N]`: five fixed situations, one trait at 0.1 vs 0.9 (others 0.5), table of total variation distance between the two action distributions per situation, against a noise floor from two identical groups.
- Setup refuses `population.values` / `population.ambition` until the pools exist, so they cannot be silently ignored.
- `tests/unit/agents/test_prompts.py` checks every template, trait description and subagent task for group-outcome words.

## 11. Acceptance criteria

- Same seed ⇒ same population file.
- Trait sensitivity test runs as a script and produces a table.
- No pool entry or template mentions a group outcome (automated keyword check + manual review).

## 12. Open questions

- Should traits drift slowly with experience in a later experiment (e.g. trust after betrayals)? Default: no.
