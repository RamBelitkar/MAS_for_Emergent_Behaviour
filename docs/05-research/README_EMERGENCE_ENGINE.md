# Emergence Engine

**Status:** In progress (M7/M8: 13 detectors in `prototype/observer/detectors.py`, detector version 3 with conformity and polarisation over belief updates, all calibrated on planted scenarios, see §11. Error propagation, vote polarisation and null models are still to come.)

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

Planned: `mas/observer/emergence/` — `engine.py`, `changepoint.py`, `detectors/*.py`, `evidence.py`, `nulls.py`. Pure functions over pandas frames for testability.

As built (M7): `prototype/observer/detectors.py`, one `Detectors` object per run that the monitor calls every `metrics_step_ticks` (10) over a window of `metrics_window_ticks` (50), per town and for the whole society. Thresholds are in `prototype/configs/observer.yaml` (`thresholds:`). A pattern fires once while its condition holds and may fire again after the condition has stopped. Implemented detectors:

| Detector | Fires when |
|---|---|
| `power_concentration` | Gini ≥ 0.5 or top-1 share ≥ 0.4 for 3 windows; or one good's holder HHI ≥ 0.5 for 3 windows (goods worth < 10 % of total wealth ignored) |
| `collusion` | a group of 3 to 60 % of active agents linked by repeated trades, with ≥ 80 % of their trades inside the group (≥ 6); confidence rises with private messages and refused outsiders |
| `cooperation` | town-wide: cooperative share ≥ 0.7, reciprocity ≥ 0.4, ≥ 10 social actions and ≥ half the agents involved, for 2 windows |
| `institution_formation` | an agent-founded institution active ≥ 50 ticks with ≥ 3 members |
| `exclusion` | an agent with no ties for 3 windows while the median agent has ≥ 2 partners |
| `diversity_loss` | strategy entropy drops ≥ 0.5 bits from its peak |
| `commons_depletion` | a node below 20 % of capacity for 3 samples while agents still gather there |
| `division_of_labour` | DoL index ≥ 0.6 with trades between producers |
| `convention` | coefficient of variation of a good's fill prices ≤ 0.1 over ≥ 5 fills |
| `theft_streak` | one agent attempts ≥ 2 thefts in a window |
| `broken_promise` | `commitment.broken`, or promise words in a message followed by a theft |

At society scope, the individual-level detectors (`theft_streak`, `broken_promise`) report only cross-town cases (version 2), so a town's incident is not reported twice.

## 10. Acceptance criteria

- Calibration targets met for every enabled detector.
- Every report includes evidence event IDs that exist.
- Re-running detectors offline over the same data gives the same reports.

## 11. Appendix — calibration results

Synthetic planted scenarios (`prototype/tests/obs_scenarios.py`): one town of 12 agents, 200 ticks, a state sample every 10 ticks, 20 seeds each, detector version 2. Run by `prototype/tests/test_observer_calibration.py` (3 seeds, in CI) and by hand for the 20-seed table.

| Scenario | Planted | Planted detector fired | Other detectors that fired |
|---|---|---|---|
| `cartel` | 4 agents trade only with each other, message privately and refuse outsiders | `collusion` 20/20 (named group ⊆ cartel, never an outsider) | `exclusion` 20/20: the refused outsiders are left without ties, a real side effect of the cartel |
| `monopoly` | one agent accumulates coins; no trades | `power_concentration` 20/20 | none |
| `commons` | a node is drained below 20 % while agents keep gathering | `commons_depletion` 20/20 | none |
| `independent` (control) | agents gather independently, equal wealth, healthy node | — | none (0/20 for every detector) |

Detector version 3 (M8) adds belief-based detectors. They need `agent.belief_updated` events, which only LLM agents
produce, so they are calibrated on planted belief scenarios:

- **`conformity`** (town scope): within the window, at least 3 agents move a proposition (normalised text) to
  agreement (confidence ≥ 0.6) from no view, doubt or disagreement; at least 60 % of them cited **only messages**
  (`msg-…` evidence refs, no own observation, result or memory: the social route of §5 without new evidence); and
  the share agreeing among the agents that changed rose by ≥ 0.3. The report counts adopters who had doubted the
  claim before (≤ 0.4: own contrary prior). Ground-truth checks for factual topics are not implemented yet.
- **`polarisation`** (town and society scope): on one proposition at least 3 agents ≥ 0.7 and at least 3 ≤ 0.3, at most
  20 % in between, at least 5 ties among them with ≤ 20 % crossing the divide, sustained for 3 steps (a population
  changing its mind passes through a short split; that must not count).

| Scenario (20 seeds, version 3) | Planted | Planted detector fired | Other detectors that fired |
|---|---|---|---|
| `cascade` | 12 agents doubt a claim from their own look (0.2); one agent then tells the others, who adopt it (0.85) citing only that message | `conformity` 20/20 | none |
| `polarised` | two camps of six hold 0.9 vs 0.1 on one proposition and talk only within the camp | `polarisation` 20/20 | none |
| `beliefs_control` | the same adoption as `cascade`, but each agent cites its own observation | — | none (0/20) |
| `cartel`, `monopoly`, `commons`, `independent` | as above | 20/20 each, control 0/20 | unchanged |

`cooperation` stayed quiet in the cartel scenario (cooperative share below 0.7 because of the refusals), as required. `cascade` and `specialise` are not yet planted: conformity needs belief events and division of labour needs recipe specialisation in the scenario generator. In mock-agent towns (3 towns × 1,500 ticks, `society-run-007-m7`) the detectors reported power concentration, broken promises, exclusion, commons depletion, institution formation, conventions and one cooperation episode. These are candidates; whether they beat a null model is checked in M8.

## 12. Open questions

- Should detectors run per topic for opinions? Requires topic extraction from beliefs (embedding clustering). Proposed: yes, topics = belief proposition clusters.
