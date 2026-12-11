# Agent Subagents

**Status:** Implemented (M3; the Summariser is not implemented, the inbox is capped instead)

## 1. Purpose and scope

An agent can optionally split its thinking into several specialised model calls — **subagents** — instead of one combined call. This document defines what subagents exist, how they are coordinated, and the rules that keep them from becoming separate actors.

Note: in §9 of [README_AGENT_ROLES_AND_WORKING](README_AGENT_ROLES_AND_WORKING.md) "subagents" refers to the many agents running on one PC. In this project the term is used only for **internal helpers of one agent**. The agents on a PC are simply "agents".

## 2. Rules

1. A subagent has **no identity**, no memory of its own and no ability to act in the world. It is a function call made by the agent.
2. Only the agent's final decision is submitted to the World Engine.
3. All subagent calls use the agent's own model profile unless the experiment explicitly assigns a `utility` profile (and records it).
4. Subagents receive only information the agent has (observation + retrieved memories).
5. Subagent outputs are validated like any model output and are not stored as chain-of-thought; only their structured results are kept (e.g. the plan steps).

## 3. Subagents

| Subagent | Input | Output | When it runs |
|---|---|---|---|
| **Perceiver** | raw observation | salient items + situation summary (used as memory query) | `subagents` mode, every cycle |
| **Belief updater** | summary, retrieved memories, current beliefs | belief updates with evidence refs | every cycle |
| **Social reasoner** | messages, social memories, relationship counters | relationship assessments, suggested replies | when inbox or nearby agents are non-empty |
| **Goal manager** | needs, beliefs, current goals, values/ambition | goal operations | every cycle |
| **Planner** | top goal, permitted actions, world rules | plan steps | when the top goal changed or the plan failed |
| **Actor** | plan, situation | final decision (one action / message / wait) | every cycle |
| **Reflector** | recent important memories | reflections | every `reflection_interval` |
| **Summariser** | long conversation or inbox | short summary | when inbox exceeds limit |

## 4. Coordination

```text
observation ─► Perceiver ─► (memory retrieval) ─► Belief updater ─┐
                                    │                             ├─► Goal manager ─► Planner ─► Actor ─► proposal
                                    └─► Social reasoner ──────────┘
```
The pipeline is a fixed DAG per cycle (no free-form agent-to-agent chatter between subagents). Independent steps (Belief updater, Social reasoner) run concurrently. If any step fails validation after retries, the cycle falls back to `single_call` mode for that cycle.

## 5. Cost control

Subagent mode multiplies model calls (4–6 per cycle vs 1). Controls:
- `lifecycle.mode` per experiment (`single_call` default).
- `subagents.enabled` list — run only some (e.g. Planner and Reflector).
- Skip rules — Social reasoner skipped when no social input; Planner skipped while the plan is still valid.
- Telemetry per subagent (`purpose` field in `model.call_completed`).

## 6. Research use

Comparing `single_call` and `subagents` modes is itself a possible experiment (does structured deliberation change group outcomes?). Because it changes behaviour, the mode is recorded in the manifest and must be constant within a condition.

## 7. Config keys

```yaml
lifecycle:
  mode: subagents
subagents:
  enabled: [perceiver, belief_updater, social_reasoner, goal_manager, planner, actor, reflector]
  utility_profile: null          # null = use the agent's own profile
  skip_social_if_empty: true
  replan_only_on_change: true
```

## 8. Events

No new event types: subagent results produce the normal lifecycle events. Each model call emits `model.call_completed` with `purpose: subagent:<name>`.

## 9. Implementation notes

`mas/agents/subagents.py` — one output model and task line per subagent; `run_pipeline` runs perceiver → (retrieval) → belief updater + social reasoner (`asyncio.gather`) → goal manager → planner → actor and merges the results into one `ModelResponse`, which goes through the same validator as single-call mode. Any failed step (after its retries) makes the cycle fall back to single-call mode, recorded as prompt version `decide-2…(fallback)`. The Reflector is the normal reflection call. The perceiver's summary is used as the memory query.

## 10. Acceptance criteria

- In `subagents` mode, the agent still submits exactly one proposal per cycle.
- A subagent cannot reference data outside the agent's observation and memories (same evidence check as single-call).
- Cost per cycle is reported per mode in the pilot.

## 11. Open questions

- Is the Perceiver worth a model call, or should salience be computed deterministically? Measure in the pilot.
