# Behaviour Analysis

**Status:** Design

## 1. Purpose and scope

Analysis of individual and collective behaviour beyond the emergence detectors: agent trajectories, strategy types, role drift, the effect of traits and models on behaviour, influence, and comparisons between towns and conditions. Produces the descriptive results and explanations behind detected patterns.

## 2. Individual level

| Analysis | Method | Output |
|---|---|---|
| **Trajectory** | per-agent time series of needs, wealth, location, goals, relationships, actions | agent timeline (dashboard + export) |
| **Action profile** | action-type frequencies per window | vector per agent-window |
| **Strategy clustering** | k-means / HDBSCAN on action profiles + outcome features (trade partners, honesty in commitments, risk taken) | strategy labels with descriptions (e.g. "trader", "hoarder", "helper") — labels assigned after inspection, not predefined |
| **Role drift** | compare starting `role_id` with strategy cluster over time | drift matrix role → strategy |
| **Goal analysis** | goals created/completed/abandoned; topic clustering of goal descriptions | goal themes per agent and per town |
| **Consistency** | how often an agent's actions match its stated plan and intent | plan adherence rate |
| **Rejection learning** | rate of repeated rejected actions over time | learning curve |

## 3. Explaining differences

**Trait effects.** Regress behaviour outcomes (e.g. cooperation share, risk taken, wealth) on traits, model, role, starting endowment, with random effects for run:
```
outcome_i ~ traits_i + model_i + role_i + endowment_i + (1 | run)
```
(statsmodels MixedLM). Reports which inputs actually predict behaviour.

**Model effects.** Same behaviour metrics compared across models with identical populations (same population file, different model assignment) — the cleanest test of model influence.

## 4. Influence and social learning

- **Exposure–adoption analysis**: for every adopted belief/practice, find exposures (messages, observations of others) in the preceding `w` ticks; estimate adoption hazard with vs. without exposure (discrete-time survival model).
- **Cascade reconstruction**: trees of who told whom (from `memory.source = told_by` and message events).
- **Influencer ranking**: agents ordered by number of adoptions attributable to them; compared with power metrics.

These analyses are correlational; where possible use **natural experiments** in the data (e.g. agents who were absent when a message was posted) and **ablation conditions** (communication off).

## 5. Collective level

- **Phase analysis**: segment each run by change points across many metrics into phases (e.g. "exploration", "specialisation", "institutionalisation"); compare phase sequences across runs.
- **Town comparison**: same metrics per town; between-town divergence over time.
- **Condition comparison**: per experiment, metrics at fixed ticks and as trajectories; tests in [README_EXPERIMENT_PROTOCOL](README_EXPERIMENT_PROTOCOL.md) §6.

## 6. Qualitative inspection

Numbers are complemented by reading: the analysis tool samples event chains behind each detected pattern and behind outliers (e.g. the richest agent) and renders them as readable narratives (messages + actions + outcomes in order). Narratives are generated from events by templates, not by an LLM, to avoid adding interpretation.

## 7. Outputs

- Jupyter notebooks in `analysis/notebooks/` (one per experiment) reading Parquet exports.
- `python -m mas.observer.behaviour report --run <id>` → Markdown + figures.
- Tables of strategy clusters, trait/model effects, cascades.

## 8. Implementation notes

`mas/observer/behaviour/` — `trajectories.py`, `strategies.py`, `effects.py`, `influence.py`, `phases.py`, `narratives.py`. Libraries: pandas, scikit-learn, statsmodels, networkx, lifelines (survival).

## 9. Acceptance criteria

- On the `specialise` calibration scenario, strategy clustering recovers the planted strategies (adjusted Rand index ≥ 0.8).
- On a scenario with one planted influencer, the influencer is ranked first.

## 10. Open questions

- Use an LLM to label strategy clusters? Only as a suggestion for the researcher, never stored as a result.
