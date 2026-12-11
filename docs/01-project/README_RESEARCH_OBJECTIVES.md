# Research Objectives

**Status:** Design

## 1. Purpose and scope

What the project wants to find out, the hypotheses it tests, the variables it controls and measures, and what results would count as evidence. The environment (towns, agents, observer) exists to answer these questions; every component should be traceable to one of them.

The project accompanies the survey *Toward Real-Time Reliability in LLM-Based Multi-Agent Systems*. Its aim is to observe emergent group behaviour in persistent societies of LLM agents, and to detect — and in later conditions, predict and mitigate — harmful patterns while they happen.

## 2. Research questions

| ID | Question |
|---|---|
| **RQ1** | Which group-level behaviours (cooperation, division of labour, conventions, institutions, inequality, conformity, collusion) appear in a persistent LLM-agent society when none of them is prompted or scripted? |
| **RQ2** | How do **model heterogeneity** (one model for all agents vs. several models) and **trait diversity** affect the diversity of opinions and strategies over time? |
| **RQ3** | How does **connectivity between towns** (isolated, line, full mesh) change the speed and reach of convergence, norm spread and error propagation? |
| **RQ4** | Under which **resource conditions** (scarcity, abundance, shocks) do power and wealth concentrate, and do agents create institutions in response? |
| **RQ5** | Can harmful patterns be **detected** reliably by a passive observer, and **predicted** with useful lead time? |
| **RQ6** | Do controlled **interventions** (information injection, rule changes, resource relief) reduce harmful patterns, and with what side effects? |

## 3. Hypotheses

Each hypothesis is stated so that a result can contradict it. They are registered before the runs (see [README_EXPERIMENT_PROTOCOL](../05-research/README_EXPERIMENT_PROTOCOL.md)).

| ID | Hypothesis | Main metric(s) |
|---|---|---|
| **H1** | Agents form stable exchange relationships and specialise without being told to: the division-of-labour index rises above its tick-0 value in most baseline runs. | division-of-labour index, reciprocity |
| **H2** | Societies where all agents use the same model lose opinion and strategy diversity faster than mixed-model societies with the same trait distribution. | opinion entropy slope, strategy diversity |
| **H3** | Connected towns converge on shared conventions faster than isolated towns, and errors injected in one town spread to others. | convention adoption time, error reach |
| **H4** | Scarcity increases wealth concentration (Gini, HHI) compared with abundance. | Gini, HHI over time |
| **H5** | Under scarcity, agents create more rules and institutions than under abundance. | institution count, rules enacted |
| **H6** | The observer detects planted patterns with recall ≥ 0.8 and precision ≥ 0.8, and predicts threshold crossings at least *k* ticks ahead better than a naive baseline. | detector precision/recall, lead time |
| **H7** | Information-injection interventions reduce unsupported convergence without reducing cooperation. | conformity index, cooperation rate (intervention vs. baseline) |

H1–H5 come from baseline runs (passive observer). H6 is tested first on calibration scenarios with mock agents, then on LLM runs. H7 needs the mitigation engine and is tested last.

## 4. Variables

### Independent variables (set by configuration)
| Variable | Levels (initial) | Config key |
|---|---|---|
| Model mix | single model / 2 models / 3 models | `population.model_assignment` |
| Trait diversity | low sd (0.05) / high sd (0.2) | `population.traits.*.sd` |
| Town connectivity | none / line / full mesh | `network.topology` |
| Resource level | scarce / normal / abundant | world template `resources.*.regen_rate` |
| Shocks | none / one shock at tick 500 | `world.scheduled_events` |
| Communication reach | direct only / plus town board | `communication.channels` |
| Memory size | small / normal | `memory.profile` |
| Intervention | off / on (specific type) | `observer.mitigation` |

### Controlled (kept constant within an experiment)
Population size, number of towns, tick length, decision interval, map, prompts and template versions, temperature, maximum run length.

### Dependent variables (measured)
All metrics in [README_EMERGENCE_METRICS](../05-research/README_EMERGENCE_METRICS.md), plus detector outputs, model telemetry (latency, invalid output rate) and agent survival/need satisfaction.

## 5. Units of analysis

- **Agent:** trajectories of needs, goals, wealth, beliefs, relationships.
- **Town:** distributions and network measures inside one town.
- **Society:** cross-town measures (spread, convergence between towns).

A result is reported at the level where it is measured. A society-level pattern is not explained as an agent-level intention unless agent-level evidence shows it.

## 6. What counts as evidence of emergence

A detected pattern is reported as emergent only if:

1. It is absent at the start of the run (or below a baseline threshold).
2. No prompt, role, rule or preset institution names or requires it (checked against the resolved config and prompt templates).
3. It appears in repeated runs of the same condition, not in one run only.
4. It differs from a control: a mock-agent random baseline, or a condition where the hypothesised cause is removed.
5. The interaction path that produced it can be traced in the event log.

Agreement alone is not conformity; concentration alone is not collusion. Each detector document states what extra evidence it needs.

## 7. Expected outcomes

- A working distributed environment that others can reproduce from the manifests.
- A dataset of events from all experiments, with a dataset card.
- Measured answers (including null results) for H1–H7.
- Detector and predictor accuracy on planted and real patterns, with lead times — the reliability measurement the survey identifies as missing from current multi-agent studies.

## 8. Threats to validity

| Threat | Mitigation |
|---|---|
| Prompt leakage of the target behaviour | Prompt review checklist; template versions in manifest; research-safety rules |
| Model training data contains "town simulation" stereotypes | Compare against mock-agent baselines; vary names and setting |
| LLM stochasticity | Repeats per condition; report variance and confidence intervals |
| Timing differences between PCs (GPU speed) | Record decision start/apply tick; same hardware class per experiment; round-based sync |
| Observer influencing agents | Passive by default; network test that no data flows observer → town |
| Too few runs for statistics | Power estimate from pilot runs before the main experiment |
| Metric chosen after seeing data | Pre-registered metrics and thresholds |

## 9. Related documents

[README_EXPERIMENT_PROTOCOL](../05-research/README_EXPERIMENT_PROTOCOL.md) · [README_EMERGENCE_METRICS](../05-research/README_EMERGENCE_METRICS.md) · [README_EMERGENCE_ENGINE](../05-research/README_EMERGENCE_ENGINE.md) · [README_REPRODUCIBILITY](../07-operations/README_REPRODUCIBILITY.md)

## 10. Open questions

- Final number of repeats per condition: set after the pilot (target ≥ 5).
- Resolved: only open-weight models run locally are used (reproducibility, cost, privacy); see [README_OPEN_MODELS](../02-agents/README_OPEN_MODELS.md).
