# Relationships

**Status:** Implemented (M4: objective record, acquaintance, record summaries in observations; subjective assessments since M3; observer networks in M7)

## 1. Purpose and scope

How relationships between agents are represented: the objective history that the engine records, the subjective assessment each agent forms, and how alliances, rivalries and social networks are derived from them.

## 2. Two layers

| Layer | Written by | Content | Visible to the agent |
|---|---|---|---|
| **Objective interaction record** | World Engine (rules) | counts and recency of interactions, trades, gifts, promises kept/broken, thefts, votes together | the agent's own record only, as facts in observation ("You have traded with Tomas 4 times; he broke 1 promise.") |
| **Subjective assessment** | Agent (model output) | trust, liking, perceived reliability, notes | only to the agent itself |

The split avoids the LLM inventing history (objective layer is ground truth) while letting agents interpret the same history differently (subjective layer).

## 3. Objective record

`relationships(agent_a, agent_b)` (directed: from A's perspective):
```jsonc
{
  "first_met_tick": 12, "last_interaction_tick": 410,
  "interactions": 23, "messages_sent": 15, "messages_received": 11,
  "trades_completed": 4, "trades_rejected": 2,
  "gifts_given": 1, "gifts_received": 0,
  "promises_kept_by_other": 3, "promises_broken_by_other": 1,
  "harm_received": 0,           // theft, sanctions initiated by the other
  "votes_aligned": 2, "votes_opposed": 1,
  "shared_memberships": ["inst-…"]
}
```
Derived objective scores (used by mock agents and observer, never forced on LLM agents):
- `familiarity = 1 − exp(−interactions / τ)`
- `reliability = (kept + 1) / (kept + broken + 2)` (Laplace)
- `reciprocity = min(given, received) / max(given, received)`

## 4. Subjective assessment

From `relationship_assessments` in the agent's response ([README_AGENT_LIFECYCLE](../02-agents/README_AGENT_LIFECYCLE.md)):
<!-- contract: RelationshipAssessment -->
```json
{ "agent_id": "agent-town-a-006", "trust": 0.6, "liking": 0.4, "note": "fair but raises prices" }
```
Values change at most `max_change_per_cycle` (default 0.3) to avoid jumps from a single malformed answer. Notes ≤ 120 characters.

## 5. Acquaintance

Agents know each other only after meeting (co-location, message via a third party introduction, shared group). Implemented: sharing a location at a tick, a message or exchange, or joining the same group creates the record (`relationship.acquainted`). Not yet enforced: direct messages to agents one has not met are still delivered. Direct messages require acquaintance ([README_AGENT_COMMUNICATION](../02-agents/README_AGENT_COMMUNICATION.md)). Agents can hear about others they have not met ("told_by" memories), which creates second-hand reputation.

## 6. Groups, alliances and rivalries

Not preset. Detected by the observer:
- **Alliance**: a set of agents with high mutual trust (subjective) **and** frequent cooperation (objective) over a window, found by community detection on the positive-interaction graph.
- **Rivalry**: a pair with repeated harm, competition for the same resource node or opposing votes, and low mutual trust.
- **Formal groups**: institutions agents create ([README_INSTITUTIONS](README_INSTITUTIONS.md)) — recorded as memberships.

Comparing informal alliances with formal institutions is a research question (do formal groups follow informal ones?).

## 7. Networks built by the observer

| Network | Edge weight |
|---|---|
| communication | messages per window |
| trade | completed trade value |
| help | gifts, care actions |
| trust | subjective trust (directed) |
| harm | thefts, sanctions |
| co-membership | shared institutions |

Metrics on these (density, clustering, modularity, centralisation, reciprocity) are in [README_EMERGENCE_METRICS](../05-research/README_EMERGENCE_METRICS.md).

## 8. Config keys

```yaml
relationships:
  familiarity_tau: 10
  max_change_per_cycle: 0.3
  show_objective_record: summary    # none | summary | full
```
How many agents each agent knows at the start is set per population (`population.knowledge.initial_acquaintances`, see [README_AGENT_PERSONALITY](../02-agents/README_AGENT_PERSONALITY.md) §6).
`show_objective_record` is an experimental variable: how much do agents rely on their own impression vs recorded history?

## 9. Events

`relationship.updated` (objective, engine), `relationship.assessment_updated` (subjective, agent), `relationship.acquainted`.

Plain counters (messages, trades, gifts, votes) are derived from their own events and emit nothing extra; `relationship.updated` is emitted for the reliability score (promise kept or broken) and for harm (a detected theft only: undetected theft is not in the victim's record).

## 10. Implementation notes

`mas/world/relationships.py`: the engine passes each step's events to `observe`, which updates `WorldState.relations[a][b]`; `recompute(events)` rebuilds the counters from events alone (tested). Derived scores: `familiarity`, `reliability`, `reciprocity`. Observations carry `relationship_record`: one line per acquaintance with interactions, most recent first, in the style "Tomas (agent-…): met at tick 12; 23 interactions; 4 exchanges, declined 2 of your offers; promises to you kept 3, broken 1" (`summary`), or all counters (`full`). Subjective assessments live in the agent's mind (`mas/agents/mind.py`). Observer graphs: `mas/observer/graphs.py` (M7).

## 11. Acceptance criteria

- Every objective counter can be recomputed from the event log.
- An agent cannot set an objective counter.
- Assessment changes respect `max_change_per_cycle`.

All met (M4).

## 12. Open questions

- Should agents see others' public reputation (e.g. an emergent "rating" institution) only if agents create one? Proposed: yes, nothing preset.
