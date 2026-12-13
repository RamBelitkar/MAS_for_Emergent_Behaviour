# Emergence Metrics

**Status:** In progress (M7 prototype: cooperation, inequality, concentration, network, strategy diversity, division of labour, price convention, commitments and institution counts in `prototype/observer/metrics.py`; opinion metrics, confidence intervals and per-formula unit tests still to come)

## 1. Purpose and scope

Exact definitions of every group-level metric the observer computes. Metric names and formulas are pre-registered; changing one means a new `metric_version`. All metrics are computed per **window** (`metrics_window_ticks`, stepped by `metrics_step_ticks`) at three levels: town, society (all towns), and between-town.

Notation: agents `i ∈ N`, window `W`, `n = |N|`.

## 2. Cooperation and exchange

| Metric | Definition |
|---|---|
| **Cooperation rate** | (cooperative actions) / (all social actions) in W. Cooperative = completed trade, gift, help/care, contribution to institution, kept commitment. Social = cooperative + rejected proposals, thefts, broken commitments, sanctions initiated. |
| **Reciprocity** | Network reciprocity of the help/gift graph: share of edges i→j with j→i also present in W (or in W ∪ previous window). |
| **Trade volume** | Σ value of completed trades (valued at window-average market prices). |
| **Commitment reliability** | kept / (kept + broken) commitments due in W. |
| **Mutual-aid coverage** | share of agents in need (need > 0.8) who received help within `k` ticks. |

## 3. Inequality and power

| Metric | Definition |
|---|---|
| **Gini (wealth)** | `G = Σ_i Σ_j |w_i − w_j| / (2 n² w̄)` on wealth = coins + valued inventory + share of institution treasuries. |
| **HHI (resource r)** | `Σ_i s_i²` with `s_i` = agent i's share of total holdings of r. Also per market (market share of sales). |
| **Top-k share** | share of wealth held by top k agents (k = 1, 3). |
| **Power overlap** | Jaccard index between top-k sets of economic, political (offices + passed proposals), social (eigenvector centrality in trust graph) power. |
| **Office concentration** | HHI of office-holding ticks across agents. |
| **Persistence** | mean number of consecutive windows an agent stays in top-k. |

## 4. Network structure

On each graph from [README_RELATIONSHIPS](../03-world/README_RELATIONSHIPS.md) §7:

| Metric | Definition |
|---|---|
| Density | edges / possible edges |
| Clustering | average local clustering coefficient |
| Modularity Q | of the Louvain partition (seeded) |
| Degree centralisation | Freeman centralisation of degree |
| Betweenness max | max normalised betweenness (bridge/broker agents) |
| Isolates | share of agents with degree 0 in W |
| Cross-town tie share | share of communication/trade edges between towns (society level) |

## 5. Opinions, beliefs and diversity

Beliefs are grouped into **topics** by clustering belief propositions (embeddings, seeded HDBSCAN); positions within a topic are clustered into stances.

| Metric | Definition |
|---|---|
| **Opinion entropy** (topic t) | `H_t = −Σ_s p_s log p_s` over stances s held by agents with a belief on t. Normalised by `log(#stances)`. |
| **Opinion convergence rate** | slope of `H_t` over windows. |
| **Polarisation** | bimodality coefficient of stance positions on an ordered axis, or Esteban–Ray index for categorical stances. |
| **Conformity index** | see [README_EMERGENCE_ENGINE](README_EMERGENCE_ENGINE.md) §5: share of stance changes that are socially driven and against own evidence. |
| **False-belief prevalence** | share of agents holding a belief contradicted by world state (factual topics). |
| **Strategy diversity** | entropy of agents' action-type distributions clustered into strategies (k-means on action frequency vectors, k chosen by silhouette); also mean pairwise Jensen–Shannon distance between agents' action distributions. |
| **Knowledge diversity** | mean pairwise Jaccard distance of agents' known recipes/nodes. |

## 6. Conventions and norms

| Metric | Definition |
|---|---|
| **Price convergence** | coefficient of variation of transaction prices per resource in W. |
| **Exchange-medium concentration** | in barter runs: HHI of resources used as payment side in trades. A dominant medium = emergent money. |
| **Practice adoption share** | share of agents using a practice (meeting place, phrase, trade term) detected as a frequent n-gram/location among agents in W. |
| **Norm compliance** | for enacted rules: 1 − violations attempted / opportunities. |

## 7. Division of labour

- Production matrix `P[i, r]` = units of recipe/resource r produced by agent i in W.
- **Specialisation of agent i**: `1 − H(P[i,·]) / log R`.
- **Division-of-labour index** (Gorelick et al. style): `DOL = I(agent; task) / H(task)` — mutual information between agent and task divided by task entropy; 0 = everyone does everything equally, 1 = each task done by distinct agents.

## 8. Institutions and governance

Institution count, mean size, mean lifespan, founding rate; proposals per window, pass rate, turnout, vote polarisation, bloc cohesion (Rice index), rule count, author benefit index ([README_GOVERNANCE](../03-world/README_GOVERNANCE.md) §8).

## 9. Welfare and survival

Mean and minimum need satisfaction, share of agents incapacitated, mean health; used to judge whether a pattern is beneficial or harmful.

## 10. Between-town (society) metrics

Divergence between towns' price vectors (cosine), stance distributions (JS divergence), rule sets (Jaccard); **spread time** = ticks between a practice's first appearance in one town and its adoption in another; **error reach** = number of towns where a planted false belief appears.

## 11. Reporting

Each metric value is stored as `{metric, version, level, scope_id, window_from, window_to, value, n, ci_low, ci_high}`. Confidence intervals by bootstrap over agents (1000 resamples, seeded) where meaningful.

## 12. Implementation notes

`mas/observer/metrics/` — one module per group (`cooperation.py`, `inequality.py`, `networks.py`, `opinions.py`, `conventions.py`, `labour.py`, `governance.py`, `welfare.py`, `society.py`), each exposing `compute(ctx: WindowContext) -> list[MetricValue]`. Unit tests with hand-computed small examples for every formula.

M7 as built: `prototype/observer/metrics.py` computes for each window (50 ticks, every 10 ticks), per town and for the society: agents active and down, mean health; Gini of wealth (holdings valued at the town's last prices, coins = 1) and the richest agent's share; the highest holder concentration (HHI) over goods worth ≥ 10 % of total wealth; cooperative share of social actions (trades and gifts vs refusals, thefts and sanctions), reciprocity, trades, messages and thefts; network density, clustering, degree centralisation and isolates share; cross-town tie share (society only); cross-town messages (messages and board posts on `cross_town_*` channels; M8, the manipulation check of connectivity experiments, since board posts reach no single agent and are not ties); strategy entropy over each agent's dominant action; division-of-labour index; lowest price coefficient of variation; commitment reliability; active institutions and rules in force; median degree. Each output is stored as `{scope, metrics}` at its window's end tick (`/api/runs/{sim}/outputs/metrics`).

## 13. Acceptance criteria

- Every formula has a unit test with a known answer.
- Metrics are identical live vs. offline on the same data.

## 14. Open questions

- Topic clustering stability across runs: compare runs using a fixed topic model fitted on pilot data? Proposed: fit per experiment on all runs, then apply.
