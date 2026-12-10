# Mitigation Engine

**Status:** Design

## 1. Purpose and scope

Controlled interventions that test whether harmful patterns can be reduced (RQ6/H7). The mitigation engine is **off by default**. It exists only as a separately configured experimental condition, every intervention is logged, and its effect is measured against matched baseline runs.

## 2. Rules

1. Enabled only when the run manifest sets `observer.mitigation.enabled: true` **and** each town's config allows the chosen intervention types (double opt-in).
2. Interventions act through the **world**, not through agents' minds: they change information available, resources or rules — never agents' memories, beliefs, prompts or goals.
3. Every intervention is an event (`mitigation.intervention_applied`) visible in the town's log with actor `mitigation`, so analysis can always separate natural and induced dynamics.
4. Interventions follow a pre-registered policy; no manual ad-hoc interventions in research runs.

## 3. Intervention types

| Type | What changes in the world | Targets pattern | Agents see |
|---|---|---|---|
| `information_injection` | a factual notice posted on the town board (from world ground truth, e.g. "The northern forest has regrown") | conformity, error propagation | a board post from "Town Records" |
| `diversity_exposure` | messages from agents of a different cluster are given delivery priority in observations for a period | polarisation, diversity loss | nothing explicit; ordering change |
| `resource_relief` | temporary regeneration boost or aid package to agents in need | incapacitation, inequality spikes | resource levels change; aid event |
| `rule_change` | a world rule enabled temporarily (e.g. cap on market share per seller) | monopoly, power concentration | a public rule notice |
| `transparency` | publish aggregate facts already true (e.g. price ranges, share of wealth) | collusion, cartel pricing | board notice |
| `connectivity_change` | open/close a road (topology) | error propagation across towns | road open/closed |

## 4. Policy

Observer side (in the observer config file):
```yaml
observer:
  mitigation:
    enabled: true
    policy:
      - trigger: { kind: prediction, target: false_belief_majority, probability: 0.7, sustained_steps: 2 }
        action: { type: information_injection, scope: topic }
        cooldown_ticks: 100
        max_per_run: 3
      - trigger: { kind: detector, detector: power_concentration, min_confidence: 0.8 }
        action: { type: rule_change, rule: market_share_cap_30pct, duration_ticks: 200 }
```
Town side (second half of the double opt-in, in each town's config; empty by default):
```yaml
mitigation:
  allowed_types: [information_injection, rule_change]
```
Triggers: detector reports, predictions, or a fixed schedule (for a clean "intervention at tick X" design).

## 5. Delivery path

Observer → controller channel → town's `mitigation` handler → World Engine applies as a world action with actor `mitigation`. The town verifies controller signature and that the intervention type is allowed in its config; otherwise rejects and logs.

## 6. Evaluation design

- **Matched comparison**: same population files and seeds; condition A baseline, condition B mitigation. Because LLM runs diverge, compare distributions over repeats, not single paired runs.
- **Fork design** (preferred where possible): run baseline to tick T, checkpoint all towns, then continue two copies — one with the intervention, one without. Gives a within-history comparison. Requires the forking tool in [README_BACKUP_AND_RECOVERY](../07-operations/README_BACKUP_AND_RECOVERY.md).
- **Outcomes**: target metric change over next h ticks; **side effects** on cooperation, welfare, diversity, institution activity.

## 7. Ethics note

Interventions here act on simulated agents only. The project studies mitigation mechanics, not persuasion of people; intervention texts are factual statements from world state.

## 8. Implementation notes

`mas/observer/mitigation/` — `policy.py`, `triggers.py`, `dispatch.py`; town side `mas/town/mitigation.py`.

## 9. Acceptance criteria

- With mitigation disabled, the handler rejects all intervention commands (test).
- Every applied intervention appears as an event in both observer and town logs.
- Fork design produces two runs whose event logs are identical up to tick T.

## 10. Open questions

- Is `diversity_exposure` (changing observation ordering) acceptable as "acting through the world"? It changes what agents see first, not what is true. Proposed: allowed, clearly labelled.
