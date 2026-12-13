# Experiment Protocol

**Status:** Implemented (M8: `mas/experiments/` - review, manifest, runner, export, statistics, report; pilot `dev-smoke` run end to end, §11)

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

As built (M8), one command does the whole pipeline on one machine:

```bash
python -m mas.experiments review configs/experiments/dev-smoke.yaml     # §4 automated checks (also run first by `run`)
python -m mas.experiments run    configs/experiments/dev-smoke.yaml     # all runs → datasets/dev-smoke/{REPORT.md, DATASET_CARD.md}
python -m mas.experiments report datasets/dev-smoke                      # report again from the exported files only
python -m mas.experiments export runs/<simulation_id> ...                # re-export after an analysis change
python -m mas.experiments rerun  runs/<simulation_id>/manifest.json --verify-exact
python -m mas.experiments compare datasets/dev-smoke/isolated/<sim> datasets/dev-smoke/connected/<sim>
python -m mas.datasets verify datasets/dev-smoke                         # SHA-256 of every exported file
```

For each condition × repeat, in an order shuffled with a generator seeded from the experiment's first seed:

1. the condition is resolved (`mas.config.resolve_condition`); the runner checks that the towns, started from the command line with the same `--set` overrides, resolve to the same config hashes;
2. `runs/<simulation_id>/manifest.json` and `resolved_config.yaml` are written (README_REPRODUCIBILITY §3); `--registered` refuses uncommitted code and unpinned model digests;
3. a fresh observer starts with its own store (`runs/<sim>/observer.sqlite`, ingestion on 127.0.0.1, a free port); a condition can name its own observer config (`observer_config:`, e.g. for a mitigation condition);
4. every town starts as its own process with `--experiment <exp>:<condition>:<repeat>` (written into every event envelope), `--manifest` (the run begins with `run.started` carrying the manifest hash) and `--observer`;
5. when the towns reach `max_ticks` the runner checks that the observer holds every event (`run_health.json`), replays each town (`--verify`), writes `population_<town>.json`, stops the observer and exports the run (README_DATA_COLLECTION §5);
6. after the last run: `datasets/<exp>/experiment.yaml`, `runs.json` (order, seeds, status), `DATASET_CARD.md`, `REPORT.md`, `run_summary.csv`, `results.json`.

Simulation ids are `society-run-<seed>-<experiment>-<condition>`. Runs on several PCs (one town per PC) are not driven by the runner yet: start the towns there with the same flags (see the commands in `runs/<sim>/logs/`).

## 9. Implementation notes

`mas/experiments/` — `manifest.py`, `runner.py`, `review.py` (keyword scan, config diff), `stats.py`, `report.py`, `__main__.py`.

- **Review** (`review.py`) renders every prompt template at high, low and middle trait levels, adds trait texts, subagent tasks, extra `--prompt-file`s and every prose value of every condition's resolved configs, and scans them with the same outcome-word pattern as the prompt hygiene test. Identifiers (action types, enum values) are skipped: agents see the neutral vocabulary of `mas.contracts.vocabulary` instead. It then diffs each pair of conditions town by town and fails on any difference not covered by a declared override (`towns.<id>.<key>` for one town), on non-empty `mitigation.allowed_types` unless mitigation is a declared variable, and on preset institutions.
- **Statistics** (`stats.py`): Welch t (primary), exact Mann–Whitney U for small samples, Hedges' g, percentile bootstrap CI of the difference in means (10 000 resamples, seeded), Holm correction within the primary family and within the secondary family.
- **Report** (`report.py`): run value of a metric = mean of its society-scope windows after the first full window (warm-up); town-scope windows if the metric has no society value. Degraded runs and runs failing the integrity check are excluded when `exclusion.degraded` is true and listed in the run-health table.

## 10. Acceptance criteria

- A full experiment (2 conditions × 3 repeats, mock agents) runs from one command and produces a report from exported data.
- The review script fails on a prompt containing a banned outcome term.

## 11. M8 pilot (`dev-smoke`, mock agents)

`python -m mas.experiments run configs/experiments/dev-smoke.yaml`: 2 conditions (isolated: `network.topology: none`; connected: `full_mesh`) × 3 repeats (seeds 1000–1002), 3 towns × 12 mock agents, 200 ticks, about 5–11 s per run on the development PC. Review passed (31 texts, conditions differ only in `network.topology`). All 6 runs healthy (0 events missing at the observer, every town replays exactly), all 6 exports verify. An isolated run re-run from its manifest gives byte-identical event logs (apart from wall-clock fields) in all three towns.

| Metric | isolated (n=3) | connected (n=3) | Difference [95% bootstrap CI] | Welch p (Holm) |
|---|---|---|---|---|
| `cross_town_tie_share` (primary) | 0.000 | 0.000 | 0.000 [0.000, 0.000] | 1.000 |
| `cross_town_messages` (manipulation check) | 0.0 | 13.7 per window | 13.7 [10.4, 19.0] | 0.036 |

What the pilot shows: the pipeline works end to end, and the condition is effective (connected towns hear from each other: news and cross-town board posts). The primary metric is 0 in both conditions because the rule-based mock agents only broadcast on the cross-town board and never send a direct cross-town message or trade with an agent of another town in 200 ticks, so no cross-town *tie* forms. `cross_town_messages` was added after the pilot as a manipulation check (secondary metric, documented in `configs/experiments/dev-smoke.yaml` and [docs/experiments/dev-smoke.md](../experiments/dev-smoke.md)); H3 needs LLM agents (or longer runs) before its primary metric can vary. Full report: `datasets/dev-smoke/REPORT.md` (regenerated by `python -m mas.experiments report datasets/dev-smoke`).

## 12. Open questions

- Pre-register on an external site (e.g. OSF) or only in the repo? Repo with commit hash at minimum.
