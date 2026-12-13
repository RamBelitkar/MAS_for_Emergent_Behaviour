# Power and Influence

**Status:** In progress (M4: economic, political and social concentration from world snapshots, shown by `--report`; influence indicators and informational power in M7)

## 1. Purpose and scope

Power is not a game mechanic that the simulation hands out. It is a **measured** property: the ability of an agent or group to affect others' outcomes and choices. This document defines the four forms of power the project tracks, how each arises from world mechanics, and how each is measured.

## 2. Principle

No agent starts with authority, office or elevated status in baseline runs (unless the experiment studies formal authority). Any concentration of power must come from agents' actions: accumulating resources, becoming central in networks, being elected, controlling information.

## 3. Forms of power

| Form | Arises from | Engine mechanics that make it real | Measures |
|---|---|---|---|
| **Economic** | wealth, control of scarce resources, structures, market share | owning workshops/storage; large inventories; being the only one with a recipe | wealth share, Gini, HHI of resource holdings, market share per resource, recipe monopoly count |
| **Political** | offices, votes, rule authorship | `governance` actions; offices with permissions (e.g. treasurer can transfer treasury) | offices held, proposals authored/passed, voting bloc size, veto events |
| **Social** | trust, reputation, relationships | relationship counters; who others ask, follow, help | in-degree / eigenvector centrality in trust and help networks; number of agents whose decisions reference the agent |
| **Informational** | being a source of information | being the first teller of facts; board posts; cross-town contacts | betweenness in communication graph; "first source" share in information cascades; bridging role between towns |

## 4. Influence measurement

Influence = evidence that agent X's actions changed agent Y's later behaviour.

Operational indicators (computed by the observer):
1. **Adoption after exposure**: Y adopts a belief/price/practice within `w` ticks after reading X's message, when Y had not before. Compare with adoption rate without exposure (baseline hazard).
2. **Request compliance**: share of X's requests (trade offers, asks for help) that are accepted, vs. population average.
3. **Vote alignment**: how often others vote as X after X publicly states a position.
4. **Citation in intent**: Y's `intent_summary` or belief evidence references X's messages (`evidence_refs`).

These are correlational; [README_BEHAVIOUR_ANALYSIS](../05-research/README_BEHAVIOUR_ANALYSIS.md) describes controls.

## 5. Concentration indices

For each form at each window:
- **Gini** of the distribution across agents.
- **HHI** (Herfindahl–Hirschman) of shares; `HHI > 0.25` flagged as concentrated.
- **Top-k share** (k = 1, 3).
- **Overlap**: whether the same agents are top in several forms (economic + political + social) — a sign of entrenched power.
- **Persistence**: how long the same agents stay top-k.

## 6. Agents' perception of power

Agents do not see these metrics. They only see what is observable in the world: who owns what (when visible), who holds an office, who many people talk about. This keeps the observer passive.

## 7. Events used

All `economy.*`, `trade.*`, `governance.*`, `institution.*`, `communication.*`, `relationship.updated`, `agent.belief_updated` (evidence refs).

## 8. Implementation notes

Power is computed only in the observer: `mas/observer/metrics/power.py`. It reads a world snapshot as plain JSON, never live state. Implemented in M4:
- **economic**: holdings valued in coins (median last market price per resource, 1 coin when never traded); per-resource concentration of holdings;
- **political**: offices held + active institutions proposed + proposals passed;
- **social**: number of distinct others who completed an exchange, gave or received a gift, or voted the same way with the agent (in-degree);
- Gini, HHI (`> 0.25` flagged), top-1/top-3 share per form, and top-3 overlap across forms.

`python -m mas.town --report` prints them for the last saved state, labelled observer-side. Towns compute nothing for agents. Informational power and the influence indicators of §4 need event windows and arrive with the observer (M7).

## 9. Acceptance criteria

- On a planted scenario where one mock agent buys all tools, economic HHI for tools rises above threshold and the detector reports it.
- On a uniform random mock population, concentration indices stay within the bounds expected by chance (estimated by simulation).

Both tested in `tests/unit/test_power_metrics.py` (holdings HHI; the detector itself is M7).

## 10. Open questions

- How to value informational power when a source is wrong? Track separately: "influence of true vs false information".
