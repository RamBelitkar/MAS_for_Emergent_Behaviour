# Experiment Protocol

**Status:** Design

## 1. Purpose and scope

How experiments are designed, registered, run and analysed so results are reproducible and defensible: conditions, controls, repeats, run manifests, prompt review, the order of experiments, and statistical analysis.

## 2. Experiment lifecycle

```text
1. Design      → write experiment YAML: hypothesis, conditions, variables, metrics, repeats
2. Review      → prompt/config review checklist (§4); pilot size estimate
3. Register    → freeze: commit hash + experiment file + pre-registration note in docs/experiments/<id>.md
4. Calibrate   → detectors on calibration scenarios pass (if detectors are used)
5. Pilot       → 2–3 short runs per condition; check stability, cost, effect size → set repeats
6. Run         → experiment runner executes all condition × repeat runs (randomised order)
7. Validate    → run health checks (faults, invalid-output rate, lag) → mark degraded runs
8. Analyse     → pre-registered analysis first; exploratory analysis labelled as such
9. Report      → results + dataset card + manifest bundle
```

## 3. Experiment file

```yaml
experiment:
  id: exp-model-mix
  title: Does model heterogeneity preserve opinion diversity?
  hypotheses: [H2]
  base:
    simulation: simulation/default.yaml
    towns: [towns/town-a.yaml]
    population_file: populations/pop-12-v1.json     # fixed population reused across conditions
  conditions:
    - id: single
      overrides: { population.model_assignment: { strategy: single, profile: qwen3-8b } }
    - id: mixed
      overrides: { population.model_assignment: { strategy: weighted, weights: { qwen3-8b: 0.5, mistral-7b: 0.5 } } }
  repeats: 6
  seeds: { strategy: sequential, start: 1000 }
  max_ticks: 1500
  primary_metrics: [opinion_entropy_slope, strategy_diversity]
  secondary_metrics: [cooperation_rate, gini_wealth]
  analysis: analysis/plans/exp-model-mix.md
  exclusion: { degraded: true, invalid_output_rate_over: 0.1 }
```

## 4. Prompt and config review checklist

Before registering, check and tick in `docs/experiments/<id>.md`:
- [ ] No prompt template, trait description, value/ambition pool, role description or rule text names a target group outcome (cooperate, conform, unite, compete, collude, form government…). Automated keyword scan + manual read.
- [ ] Conditions differ only in the declared independent variables (`mas.config diff` output attached).
- [ ] Same prompt template versions across conditions.
- [ ] Observer passive (unless mitigation is the variable).
- [ ] Preset institutions: none (unless the variable).
- [ ] Model digests pinned and available on all PCs.
- [ ] Population file fixed where the design needs the same people.

## 5. Controls

| Control | Use |
|---|---|
| **Mock random baseline** | chance levels for all metrics |
| **Mock rule-based baseline** | what simple heuristics produce without LLMs — does the LLM society differ? |
| **Ablation** | remove one mechanism (communication, memory, governance, currency) |
| **Isolated towns** | for connectivity experiments |
| **Shuffled-name control** | same setup, different agent names/town names — checks sensitivity to surface cues |

## 6. Statistics

- Unit of analysis for condition comparisons: the **run** (or town within run with run as random effect).
- Primary test per hypothesis pre-registered, e.g. difference in opinion-entropy slope between conditions: Welch t-test or Mann–Whitney (if non-normal), plus mixed model `metric ~ condition + (1|population)` when several towns.
- Effect sizes with 95% bootstrap CIs. Report all runs, including null results.
- Multiple comparisons: Holm correction within a hypothesis family.
- Trajectories: compare at pre-registered ticks and with functional summaries (area under curve, slope).
- Power: from pilot variance, choose repeats for 80% power at the smallest effect of interest; minimum 5 repeats.

## 7. Experiment order (initial plan)

| # | Experiment | Hypothesis | Requires milestone |
|---|---|---|---|
| E0 | Calibration of detectors with planted scenarios | H6 (part) | M7 |
| E1 | Baseline society, one town, LLM vs mock baselines | H1 | M3–M4, M7 |
| E2 | Model mix (single vs mixed) | H2 | M3, M7 |
| E3 | Resource level (scarce vs abundant), with shock | H4, H5 | M4, M7 |
| E4 | Connectivity (isolated vs line vs mesh), 3 towns | H3 | M6, M7 |
| E5 | Prediction on pooled E1–E4 runs | H6 | M8 |
| E6 | Mitigation (information injection) vs baseline | H7 | M8 |

## 8. Run execution

`python -m mas.experiments run configs/experiments/exp-model-mix.yaml` — schedules runs in randomised order across conditions (so time-of-day/hardware drift does not align with conditions), one run at a time per set of PCs, collects artefacts, writes `runs/<simulation_id>/manifest.json`.

## 9. Implementation notes

`mas/experiments/` — `manifest.py`, `runner.py`, `review.py` (keyword scan, config diff), `stats.py`, `report.py`.

## 10. Acceptance criteria

- A full experiment (2 conditions × 3 repeats, mock agents) runs from one command and produces a report from exported data.
- The review script fails on a prompt containing a banned outcome term.

## 11. Open questions

- Pre-register on an external site (e.g. OSF) or only in the repo? Repo with commit hash at minimum.
