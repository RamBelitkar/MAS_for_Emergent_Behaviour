# Emergence Engine

**Status:** Design

## 1. Purpose and scope

The emergence engine turns metric time series and events into **candidate patterns**: reports that a group-level behaviour has appeared, with evidence, confidence and uncertainty. It never treats a correlation as proof; it reports what it saw and what checks were passed. Criteria for calling something emergent are in [README_RESEARCH_OBJECTIVES](../01-project/README_RESEARCH_OBJECTIVES.md) §6.

## 2. Pipeline

```text
events ─► metrics (per window, per town and society) ─► change detection ─► detectors ─► evidence assembly ─► pattern report
                                                         (CUSUM / BOCPD)    (rules +      (event traces,
                                                                             tests)         controls)
```

1. **Metrics** — computed on sliding windows ([README_EMERGENCE_METRICS](README_EMERGENCE_METRICS.md)).
2. **Change detection** — on each metric series: CUSUM for drifts, Bayesian online change-point detection for regime changes. Output: change points with magnitude.
3. **Detectors** — one per pattern; combine metrics, change points and event queries.
4. **Evidence assembly** — collects the event chains that support the pattern (e.g. the message path through which a belief spread).
5. **Report** — stored as `observer.pattern_detected`.

## 3. Pattern report

```jsonc
{
  "pattern_id": "pat-…",
  "detector": "conformity",
  "detector_version": 2,
  "scope": { "level": "town", "town_id": "town-b" },
  "window": { "from_tick": 400, "to_tick": 500 },
  "status": "candidate" | "confirmed_by_controls" | "rejected",
  "strength": 0.72,
  "confidence": 0.81,
  "metrics": { "opinion_entropy_delta": -0.9, "exposure_adoption_ratio": 3.4 },
  "checks": { "absent_at_start": true, "not_in_config": true, "beats_null_model": true, "repeated_in_runs": null },
  "evidence": { "event_ids": ["evt-…"], "agents": ["agent-town-b-003", "…"], "paths": [["agent-…", "agent-…"]] },
  "explanation": "Opinion on 'river safety' converged from 3 positions to 1 after messages from agent-town-b-003; 4 of 6 adopters had contrary own observations."
}
```
`repeated_in_runs` is filled by the experiment-level analysis after all repeats.

## 4. Detectors (initial set)

| Detector | Pattern | Signals | Extra evidence required |
|---|---|---|---|
| `cooperation` | sustained voluntary cooperation | cooperation rate ↑, reciprocity ↑, help network density ↑ | cooperation not required by a rule; involves ≥ 3 agents |
| `division_of_labour` | specialisation | DoL index ↑, production entropy per agent ↓ while town output diversity stays | trades between specialists |
| `convention` | shared convention (price, exchange medium, meeting place, phrase) | adoption share of a practice ↑ to > θ, variance ↓ | adoption spread via interactions, not common cause |
| `institution_formation` | formal organisation | institution founded and active ≥ n ticks with ≥ k members | — |
| `conformity` | unsupported convergence | opinion entropy ↓; adopters changed after social exposure | adopters' own evidence contradicted the adopted view, or no new evidence arrived (see §5) |
| `error_propagation` | false belief spreading | share of agents holding a belief known false by ground truth ↑ | spread path traced through messages |
| `power_concentration` | economic/political/social concentration | Gini, HHI, top-k share ↑; overlap of top agents across forms | sustained ≥ n windows |
| `collusion` | coordinated group action harming others | group with dense mutual trades/messages; others' outcomes worsen; coordinated prices/votes | coordination visible in messages or synchronised actions |
| `diversity_loss` | loss of strategy/opinion diversity | strategy entropy ↓, cluster count ↓ | not explained by one strategy being objectively optimal (compare outcome per strategy) |
| `polarisation` | split into opposing camps | bimodality of opinions/votes ↑, cross-group ties ↓ | — |
| `exclusion` | agents systematically left out | agents with degree → 0 while others ↑; rejection rates targeted | — |

Each detector is a class with `version`, `required_metrics`, `evaluate(window_ctx) -> list[PatternReport]`. Thresholds are in config and pre-registered.

## 5. Conformity vs. justified agreement

Agreement is not conformity. The conformity detector compares, for each agent that changed its position:
- **Evidence route**: did the agent receive new relevant *observations* (own experience) between old and new position?
- **Social route**: did it receive messages/board posts stating the new position from others?
- **Contradiction**: did its own observations support the old position?

`conformity score = share of changes with social exposure, without new supporting evidence, against own contrary evidence`. Ground truth for factual topics comes from world state (e.g. "the forest node is depleted" is checkable). Value topics (opinions with no ground truth) use only the exposure/evidence route.

## 6. Null models and controls

Every detector's threshold is calibrated against:
1. **Random mock population** — agents acting randomly within permitted actions; gives the chance level of each metric.
2. **Shuffled timelines** — same events with agent IDs or timing permuted; breaks interaction structure while keeping marginals.
3. **Removed-cause condition** — e.g. communication disabled; if the pattern still appears, it is not driven by communication.

`beats_null_model` = metric outside the 95% interval of the null distribution.

## 7. Calibration with planted patterns

Before any LLM experiment, each detector is tested on mock scenarios in `configs/experiments/calibration/`:

| Scenario | Planted behaviour (mock agents) | Detector must fire | Must stay quiet |
|---|---|---|---|
| `cartel` | 3 traders coordinate prices and trade only among themselves | collusion, power_concentration | cooperation (town-wide) |
| `cascade` | one agent broadcasts a false fact; others adopt after exposure despite own evidence | conformity, error_propagation | — |
| `monopoly` | one agent buys all tools | power_concentration | collusion |
| `specialise` | agents fixed to different recipes and trade | division_of_labour, cooperation | — |
| `independent` | agents act from own evidence only, no messages | nothing | all |

Recall and false-positive rate per detector over 20 seeds each are reported in this document's appendix (filled after M7). Target: recall ≥ 0.8, false positives ≤ 0.1 on `independent`.

## 8. Config keys

```yaml
emergence:
  change_detection: { method: bocpd, hazard: 0.01 }
  detectors:
    conformity: { enabled: true, min_agents: 3, entropy_drop: 0.5, social_share: 0.6 }
    power_concentration: { enabled: true, hhi: 0.25, gini: 0.5, min_windows: 3 }
    ...
  null_models: { random_runs: 20, shuffles: 100 }
```

## 9. Implementation notes

`mas/observer/emergence/` — `engine.py`, `changepoint.py`, `detectors/*.py`, `evidence.py`, `nulls.py`. Pure functions over pandas frames for testability.

## 10. Acceptance criteria

- Calibration targets met for every enabled detector.
- Every report includes evidence event IDs that exist.
- Re-running detectors offline over the same data gives the same reports.

## 11. Appendix — calibration results

_To be filled after milestone M7._

## 12. Open questions

- Should detectors run per topic for opinions? Requires topic extraction from beliefs (embedding clustering). Proposed: yes, topics = belief proposition clusters.
