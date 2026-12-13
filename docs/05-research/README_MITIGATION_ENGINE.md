# Mitigation Engine

**Status:** Implemented (M8: information injection, transparency and resource relief end to end; diversity exposure, rule change and connectivity change are rejected as not implemented; §8)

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

Planned: `mas/observer/mitigation/` — `policy.py`, `triggers.py`, `dispatch.py`; town side `mas/town/mitigation.py`.

As built (M8):

- **Observer policy** — `prototype/observer/mitigation.py`, configured under `mitigation:` in the observer config
  (`mas.contracts.config.ObserverMitigation`; a policy without `enabled: true` is a config error). Triggers: a
  detector report (`detector`, `min_confidence`, town scope only), a prediction (`target`, `probability`) or a fixed
  tick (`schedule`), counted `sustained_steps` times; `cooldown_ticks` per rule and town, `max_per_run` per rule.
  Actions carry `type` and `parameters` that select facts, amounts and limits, never text. Every decision is an
  observer output of kind `intervention` (with `sent: true|false`), recomputed offline like every other output
  but **sent only in live mode**: the observer attaches the dispatcher after its start-up rebuild.
- **Delivery** — the controller channel is the town's own authenticated observer link: the observer sends
  `{kind: intervention, intervention_id, intervention_type, policy_rule, trigger, parameters, signature}` (Ed25519 over
  canonical JSON) on the connection the town opened; nothing else changes on the link and no port opens on the town.
- **Town handler** — `mas/town/mitigation.py`: checks the signature (observer key), the run and town ids, then the
  town's `mitigation.allowed_types` (empty by default → `not_allowed`), the type (`type_not_allowed`,
  `not_implemented`) and the request schema (`invalid`); duplicates are ignored. Accepted interventions are applied
  at the start of the next tick, after world processes and network input.
- **World** — `mas/world/mitigation.py`, actor `mitigation`: `information_injection` posts a "Town Records" notice
  on the town board with the current levels of the town's resource sources (optionally one resource);
  `transparency` posts aggregate facts already true (share of coins held by the richest quarter, residents without
  coins, last market prices); `resource_relief` gives `qty` (1–10) of a non-currency resource to active agents whose
  hunger is ≥ `need_over` or health < `health_under` (at most `max_agents`), created with cause `aid` and logged as
  `economy.transfer_made` (kind `aid`) and `world.resource_changed`. Then `mitigation.intervention_applied` with the
  effects (board message id and text, agents aided). Refusals are `mitigation.intervention_rejected`. Replay
  re-applies logged interventions, so a run with interventions still replays exactly.
- **As an experimental condition** — give the mitigation condition its own observer config
  (`observer_config: prototype/configs/<file>.yaml` in the experiment file) and the town opt-in as an override
  (`mitigation.allowed_types: [information_injection]`); the review then accepts the non-empty opt-in.

Example observer config:
```yaml
observer:
  mitigation:
    enabled: true
    policy:
      - id: notice-on-depletion
        trigger: { kind: detector, detector: commons_depletion, min_confidence: 0.6 }
        action: { type: information_injection, parameters: { resource: wood } }
        cooldown_ticks: 100
        max_per_run: 3
```

Tests: `tests/unit/town/test_mitigation.py` (disabled town rejects every type; only allowed and implemented types;
application through the World Engine; replay after interventions) and `prototype/tests/test_observer_mitigation.py`
(off by default the observer sends no intervention frame; a town without opt-in rejects; with both opt-ins the
intervention is applied and the same event is in the town log and the observer log; policy cooldown and cap).
The fork design (§6) needs the checkpoint fork tool and is not built yet.

## 9. Acceptance criteria

- With mitigation disabled, the handler rejects all intervention commands (test).
- Every applied intervention appears as an event in both observer and town logs.
- Fork design produces two runs whose event logs are identical up to tick T.

## 10. Open questions

- Is `diversity_exposure` (changing observation ordering) acceptable as "acting through the world"? It changes what agents see first, not what is true. Proposed: allowed, clearly labelled.
