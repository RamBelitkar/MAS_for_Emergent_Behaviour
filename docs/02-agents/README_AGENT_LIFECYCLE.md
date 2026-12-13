# Agent Lifecycle: Perception → Beliefs → Goals → Planning → Action → Learning

**Status:** Implemented (M3: single-call and subagent modes; M4: groups, proposals and relationship record in observations, agent vocabulary)

## 1. Purpose and scope

The exact steps of one decision cycle, the data that enters and leaves each step, and which parts are done by the LLM and which by deterministic code. The overview and the reasoning behind the cycle are in §6 of [README_AGENT_ROLES_AND_WORKING](README_AGENT_ROLES_AND_WORKING.md); scheduling is in [README_AGENT_RUNTIME](README_AGENT_RUNTIME.md).

Also covered: the agent's lifecycle *as an entity* — spawn, active, resting, migrating, removed.

## 2. Entity lifecycle

```text
          spawn
            │
            ▼
   ┌──── active ◄────┐
   │     │   ▲       │
   │ rest│   │wake   │ arrive
   │     ▼   │       │
   │   resting   migrating ──► (other town: active)
   │                 ▲
   │ energy/health 0 │ accepted migration
   ▼                 │
 incapacitated ──► removed (if world allows death/leaving)
```

Each transition is an event (`agent.spawned`, `agent.status_changed`, `agent.migrated_out/in`, `agent.removed`). Transitions are made by the World Engine, not by the model; the model can only propose actions that lead to them (e.g. `rest`, `migrate.request`).

## 3. The decision cycle

```text
 ┌────────────┐  ┌────────────┐  ┌──────────┐  ┌────────┐  ┌──────────┐  ┌──────────┐
 │ 1 PERCEIVE ├─►│ 2 BELIEFS  ├─►│ 3 GOALS  ├─►│ 4 PLAN ├─►│ 5 ACTION ├─►│ 6 LEARN  │
 └────────────┘  └────────────┘  └──────────┘  └────────┘  └──────────┘  └──────────┘
   deterministic    LLM            LLM           LLM         LLM proposes,  deterministic
                    (validated)    (validated)   (brief)     engine decides  + LLM memory
                                                                              candidates
```

Steps 2–5 are produced by **one** model call returning one structured response (default), or by subagent calls when enabled ([README_AGENT_SUBAGENTS](README_AGENT_SUBAGENTS.md)). One call is cheaper and keeps the steps consistent.

### Step 1 — Perceive (deterministic)
Input: world state, agent location, agent's pending inbox.
Output: **observation packet**:
<!-- contract: ObservationPacket -->
```json
{
  "tick": 412, "time_of_day": "evening", "season": "winter",
  "self": { "location": "loc-market", "energy": 0.41, "health": 0.9,
            "inventory": {"food": 1, "wood": 3, "coins": 12},
            "needs": {"food": 0.72, "safety": 0.3, "belonging": 0.55, "knowledge": 0.2} },
  "nearby_agents": [{ "agent_id": "agent-town-a-006", "name": "Tomas", "activity": "selling food" }],
  "visible_resources": [{ "node_id": "node-orchard-1", "resource": "food", "level": "low" }],
  "inbox": [{ "message_id": "msg-01JF3ZQ8K7N2FW9P3GXAQ4HYBR", "from": "agent-town-a-003", "text": "Tomas has fresh food at the market today.", "channel": "direct" }],
  "outcomes": [{ "proposal_id": "prop-01JF3ZQ8K7W9P3GXAQ4HYBR5JZ", "result": "rejected", "reason": "insufficient_resources" }],
  "recent_public_events": ["The council posted a new rule: market fee 1 coin."],
  "rules_in_force": [{ "rule_id": "rule-01JF3ZQ8K73GXAQ4HYBR5JZCS6", "text": "Market fee 1 coin per sale" }],
  "permitted_actions": ["move", "gather", "trade.propose", "market.order", "communication.send", "rest", "wait"]
}
```
More lists appear when relevant: `open_trades` (trade proposals addressed to the agent: `tx_id`, `from`, `offer`, `request`, `expires_at_tick`), `market_quotes` (best bid, best ask and last price per resource, only while the agent is at a market), `groups` (`GroupView`: the agent's own groups, groups it is invited to found, other active groups; members also see members, offices, treasury and applicants), `open_proposals` (`ProposalView`: open decisions in the agent's groups, with `can_vote`, `your_vote` and, for open ballots, the tally) and `relationship_record` (one line per acquaintance from the engine's objective record, [README_RELATIONSHIPS](../03-world/README_RELATIONSHIPS.md) §10). Open proposal ids may be cited as evidence. `rules_in_force` lists rules that reach the agent, with a machine summary and the proposal text.

### Step 1a — Agent vocabulary
The words *institution*, *governance* and *consensus* name outcomes the project observes, so agents never see them (AGENTS.md §4). Agents see the same mechanics under neutral names: `group.propose|found|join|leave|invite|expel|contribute|spend|amend|dissolve`, `proposal.make|vote`, the parameter `group_id`, scope kind `group` and decision rule `no_objection`. The mapping is `mas/contracts/vocabulary.py`; prompts, the JSON schema sent to the model and validation errors use the agent names, and the response is translated back before validation. Events, storage and docs keep the internal names. `tests/unit/agents/test_vocabulary.py` checks a prompt with groups and proposals for outcome words.

Partial information: only what is in the agent's location, inbox, public board and its own body. Size is capped (`observation.max_items` per list, most relevant first).

### Step 2 — Update beliefs (LLM)
The model returns belief updates: `{proposition, confidence, evidence_refs}`. The runtime checks that each `evidence_ref` points to an item in the observation or retrieved memories (an agent cannot cite evidence it does not have). Beliefs are capped (`beliefs.max_active`); lowest-confidence/oldest are archived to memory.

### Step 3 — Form or revise goals (LLM)
Goal operations: `create`, `reprioritise`, `complete`, `abandon`, each with a short reason. Max active goals (`goals.max_active`, default 5). Needs above threshold are shown to the model as pressures, not as goals: the agent decides what to do about them.

### Step 4 — Plan (LLM, brief)
A plan is a list of ≤ 5 intended next steps attached to a goal, stored as `current_plan`. It is not executed automatically; it is shown again at the next cycle so the agent can continue or change it. No chain-of-thought is stored, only the plan steps.

### Step 5 — Decide and propose action (LLM → World Engine)
Exactly one of: one action proposal, one message (communication is an action), or `wait`. Validated against `permitted_actions` and the action's parameter schema, then submitted. See the action catalogue in [README_WORLD_ENGINE](../03-world/README_WORLD_ENGINE.md).

### Step 6 — Learn (deterministic + LLM)
- The outcome arrives (same tick or later) and is added to the next observation.
- **Memory candidates** from the model response are scored and stored ([README_AGENT_MEMORY](README_AGENT_MEMORY.md)).
- **Skills** change deterministically: successful use of a skill increases it (`+α·(1-skill)`), long disuse decays it.
- **Relationship** objective counters are updated by the engine; the agent's subjective assessment is updated next cycle from the model.
- **Reflection** runs every `reflection_interval` cycles: the agent summarises recent memories into higher-level insights (one extra model call).

## 4. Response schema (single-call mode)

<!-- contract: ModelResponse -->
```json
{
  "belief_updates":   [{ "op": "upsert", "proposition": "Tomas sells food fairly", "confidence": 0.7, "evidence_refs": ["msg-01JF3ZQ8K7N2FW9P3GXAQ4HYBR"] }],
  "goal_updates":     [{ "op": "create", "description": "Get enough food for winter", "priority": 0.8, "reason": "food need is high" }],
  "relationship_assessments": [{ "agent_id": "agent-town-a-006", "trust": 0.6, "note": "fair trade last week" }],
  "plan": { "goal_id": "goal-01JF3ZQ8K7HYBR5JZCS6K0DT7M", "steps": ["buy food at market", "gather wood tomorrow"] },
  "decision": {
    "type": "act",
    "action": { "action_type": "market.order", "parameters": { "side": "buy", "resource": "food", "qty": 2, "price": 3 } },
    "intent_summary": "Buy food before it runs out."
  },
  "memory_candidates": [{ "summary": "Food prices rose after the new market fee.", "type": "semantic", "importance_hint": 0.6 }]
}
```
The pydantic model is generated per agent (the `action_type` enum contains only permitted actions) and passed to the model as a JSON schema for constrained output where the provider supports it.

## 5. What the LLM does vs. the code

| Step | LLM | Code |
|---|---|---|
| Perceive | — | builds packet, enforces partial view |
| Beliefs | proposes updates | checks evidence refs, caps, stores |
| Goals | creates/revises | caps, stores, events |
| Plan | writes steps | stores |
| Action | proposes | validates schema; World Engine validates rules |
| Learn | suggests memories, reflections | scores, stores, updates skills and needs |

## 6. Config keys

```yaml
lifecycle:
  mode: single_call             # single_call | subagents
  observation: { max_items: 8 }
  beliefs: { max_active: 20 }
  goals: { max_active: 5 }
  reflection_interval: 10       # cycles
  skills: { learn_rate: 0.05, decay_per_100_ticks: 0.02 }
```

## 7. Events

`agent.observation_received`, `agent.belief_updated`, `agent.goal_created|completed|abandoned`, `agent.state_updated` (plan), `agent.decision_proposed`, `memory.created`, `memory.reflected`, `agent.status_changed`.

## 8. Implementation notes

M3 layout (flatter than first planned):
- Perceive: `mas/world/perception.py` builds the packet (M2); the town runtime adds a `KnowledgeView` (map, known spots and recipes, structure costs).
- `mas/agents/prompts.py` — templates as Python strings, not `.j2` files (no template dependency). Versions `decide-3+personality-1`, `reflect-1`, `subagents-3+personality-1` (`-2`: M4 group and proposal actions, agent vocabulary; `-3`: M6 cross-town channels and `migrate.request`, offered only when migration is enabled and a road is open; the observation lists `other_towns`) are recorded in `agent.decision_proposed.prompt_template_version`. Structured data sits in `<knowledge>`, `<memories>` and `<observation>` blocks as compact JSON.
- `mas/agents/mind.py` — `ResponseValidator` (JSON → `response_model_for(permitted)` → evidence, goal-id, plan and person checks) and `apply_response` (beliefs, goals, assessments, plan, with their events).
- `mas/agents/llm.py` — the cycle and reflection; `mas/agents/subagents.py` — subagent mode.
- Skills are learned on the world side (`mas/world/actions.py`, `lifecycle.skills.learn_rate`).

Validation is all-or-nothing: an answer with one bad item (e.g. a belief citing an id the agent was not shown, or an extra field) is invalid as a whole and retried with the error, so the invalid-output rate measures exactly how often a model fails the contract. The schema sent to the model has `$ref`s inlined (`mas/models/schema.py`). Reflection runs every `memory.reflection.interval_cycles` cycles or when new importance passes `memory.reflection.threshold`; `lifecycle.reflection_interval` is not used.

## 9. Acceptance criteria

- A belief citing evidence the agent did not receive is rejected.
- An agent whose action failed sees the failure reason in its next observation.
- Two agents with different histories in the same situation can produce different decisions (tested with fixed model output stubs + mock agents).

## 10. Open questions

- Does single-call mode reduce belief/goal quality compared with subagent mode enough to matter? Measure in a pilot.
