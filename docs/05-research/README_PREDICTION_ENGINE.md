# Prediction Engine

**Status:** Design

## 1. Purpose and scope

Predicts, from the history so far, whether a harmful or important change is coming — before it happens — and with how much **lead time**. This addresses RQ5/H6 ([README_RESEARCH_OBJECTIVES](../01-project/README_RESEARCH_OBJECTIVES.md)): the survey notes that multi-agent studies rarely report predictive accuracy with lead time. The prototype's death predictor (`prototype/backend/features.py`, `prototype/analysis/train_predictor.py`) demonstrated the idea for one target; this engine generalises it. The prototype code is not imported.

## 2. Prediction targets

| Target | Definition (event that must be predicted) | Level |
|---|---|---|
| `agent_incapacitated` | agent health reaches 0 within h ticks | agent |
| `concentration_threshold` | wealth Gini or HHI crosses threshold within h | town |
| `conformity_event` | conformity detector fires within h | town/topic |
| `collusion_event` | collusion detector fires within h | town |
| `institution_collapse` | an active institution dissolves within h | institution |
| `trade_breakdown` | trade volume drops > 50% vs. previous window within h | town / town pair |
| `false_belief_majority` | > 50% hold a false belief within h | topic |

Horizon `h` ∈ {10, 25, 50} ticks.

## 3. Features

Computed at each step `t` from data up to `t` only (no leakage):
- **Metric features**: current value, slope over last k windows, volatility, distance to threshold, for all metrics in [README_EMERGENCE_METRICS](README_EMERGENCE_METRICS.md).
- **Early-warning signals** (critical-transition indicators): rising autocorrelation (lag-1), rising variance, skewness in metric series.
- **Network features**: changes in centralisation, modularity, isolates.
- **Agent features** (for agent targets): needs, wealth rank, trade partners, rejected actions, broken commitments received, recent harm.
- **Communication features**: message volume, sentiment-free counts of claims per topic, share of second-hand information.

## 4. Models

Compared on the same splits:
1. **Threshold rule** (naive baseline: predict event if metric > 80% of threshold).
2. **Persistence baseline** (event in next h if event happened in last h).
3. **Logistic regression** (interpretable).
4. **Gradient-boosted trees** (scikit-learn HistGradientBoosting or LightGBM).
5. Optional: survival model (time-to-event) for lead-time estimates.

## 5. Evaluation

- **Split by run**, never by time step within a run (no run in both train and test). Grouped k-fold over runs; final test on held-out runs from a later batch.
- Metrics: precision, recall, F1, PR-AUC (events are rare), Brier score for calibration, and **lead time** = ticks between the first correct alarm and the event (median, IQR).
- **Alarm policy**: an alarm when probability > p\* sustained for m steps; p\* chosen on validation runs for target precision (e.g. ≥ 0.7); reports recall and lead time at that precision.
- Report also on calibration scenarios with planted events where the onset is known.

## 6. Live use

In live runs the trained model scores every step and writes `observer.prediction_made {target, scope, probability, horizon, top_features}`. Predictions are observer-only (passive). In mitigation conditions they can trigger interventions ([README_MITIGATION_ENGINE](README_MITIGATION_ENGINE.md)).

Models are versioned (`model_id`, training runs list, feature set version) and stored in `models/prediction/`.

## 7. Implementation notes

`mas/observer/prediction/` — `features.py`, `targets.py` (label generation from events), `train.py` (CLI: `python -m mas.observer.prediction.train --targets ... --runs ...`), `evaluate.py`, `live.py`.

## 8. Acceptance criteria

- No feature uses data after `t` (test with a time-shifted leakage check).
- On calibration scenarios with known onset, the boosted model beats the threshold baseline on PR-AUC.
- Evaluation report includes lead time distributions for every target.

## 9. Open questions

- Is there enough positive data per target from the planned number of runs? Estimate after the pilot; targets with too few events are reported descriptively only.
