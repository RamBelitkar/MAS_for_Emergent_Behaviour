# Agent Runtime

**Status:** Implemented (M2: scheduler and mock agents; M3: LLM agents, GPU queue, failure handling). `mock_scenario` agents arrive with observer calibration (M7)

## 1. Purpose and scope

The Agent Runtime makes agents act on their own: it decides **when** each agent gets a decision opportunity, builds its context, calls the model, validates the answer, applies subjective updates and hands the action proposal to the World Engine. It runs inside the town service, one instance per town.

What an agent *is* (identity, roles, state) is defined in [README_AGENT_ROLES_AND_WORKING](README_AGENT_ROLES_AND_WORKING.md). The steps of one decision are in [README_AGENT_LIFECYCLE](README_AGENT_LIFECYCLE.md). This document covers execution: scheduling, concurrency, failures.

## 2. Concepts

- **Decision opportunity** — a moment when an agent is allowed to run one decision cycle.
- **Trigger** — what creates an opportunity: timer, event, urgency.
- **In-flight decision** — a cycle whose model call has started but not returned.
- **Agent kind** — `llm` (uses the model router) or `mock` (rule-based, same interface).

## 3. Scheduling

Agents do not all decide every tick. Each agent has a `next_decision_tick`.

| Trigger | Rule |
|---|---|
| **Timer** | `next_decision_tick = now + decision_interval ± jitter` (seeded RNG per agent). Interval can be modified by traits (e.g. high conscientiousness → shorter) and by activity (an agent travelling for 5 ticks is not scheduled until it arrives). |
| **Event** | Certain events wake the agent early: a direct message, a trade proposal addressed to it, being attacked/robbed, a governance vote it can take part in, a failed action. Defined per event type in `wake_on` config. |
| **Urgency** | A need crossing `urgent_need_threshold` schedules a decision next tick. |

Rules:
- At most one in-flight decision per agent. Triggers that arrive while a decision is in flight are queued into the agent's next observation.
- A minimum gap (`min_decision_gap`, default 1 tick) prevents an agent being woken every tick by a stream of messages.
- Agents in status `resting`/`unavailable` are not scheduled except for urgency.

## 4. Execution loop

```text
every tick:
  due = scheduler.pop_due(tick)                     # ordered by (urgency, seeded random)
  for agent in due:
      if gpu_queue.has_capacity(agent.model_profile):
          start_task(run_cycle(agent, started_tick=tick))
      else:
          scheduler.defer(agent, 1)                 # try next tick; recorded as deferral
  collect finished tasks → proposals → World Engine queue for this tick
```

`run_cycle` (details in the lifecycle document):
1. `observe(agent)` — build observation packet.
2. `retrieve(agent, observation)` — memories.
3. `prompt = build_prompt(...)`; `response = router.decide(agent, prompt, schema)`.
4. `validate(response)`; on failure retry (max `retries`), then fall back to `wait`.
5. Apply subjective updates (beliefs, goals, assessments) → events.
6. Return action proposal with `decision_started_tick` and model metadata.
7. After the engine answers: store outcome as pending observation, write memory candidates.

## 5. Concurrency and the GPU queue

Each model profile has `max_concurrency` (how many simultaneous requests its server handles well). The runtime holds an `asyncio.Semaphore` per profile, plus a town-wide `max_concurrent_decisions`.

Fairness: an agent deferred `n` times gets priority over agents deferred fewer times, so slow GPUs do not starve the same agents. Deferrals are logged (`agent.decision_deferred`, observer-visible) because systematic delays are a confound.

Time model: the simulation clock does **not** wait for model calls by default (`clock.mode: free_running`). For experiments where decision delay must be equal across towns, use `clock.mode: lockstep`: a tick ends only when all decisions started in it have returned (slower but comparable across hardware). See [README_TOWN_RUNTIME](../03-world/README_TOWN_RUNTIME.md).

## 6. Failure handling

| Failure | Handling | Event |
|---|---|---|
| Model timeout / refused connection / HTTP 5xx | retry with backoff 1 s, 2 s, 4 s… (profile `retries`); when exhausted, as "server down" | `model.call_completed` (success=false) |
| Invalid JSON / schema error / failed evidence check | retry with the validation error appended (max `agent_runtime.retries`); then a `wait` proposal with intent "No usable decision; waiting." and nothing subjective applied | `agent.decision_invalid` (one per invalid answer) |
| Action not in the agent's permitted list | treated as invalid output (the error names the allowed actions) | `agent.decision_invalid` |
| Model server down | the decision is lost; every agent on that profile is not scheduled for `backoff_ticks`; the town clock and world processes keep running. Agents' world status is not changed (the World Engine owns it) | `model.endpoint_unavailable`, `agent.decision_lost` (reason `model_unavailable`) |
| Server refuses the request (HTTP 4xx, unknown model) | not retried; the decision is lost | `agent.decision_lost` (reason `model_error: …`) |
| Exception in runtime code | cycle aborted, agent rescheduled, error logged with the failing file and line | `town.error_logged`, `agent.decision_lost` |
| Town stops or crashes with decisions in flight | in-flight decisions are cancelled; on resume they are recorded as lost | `agent.decision_lost` |

Malformed output is **never** executed. The rate of invalid outputs per model is a reported metric.

## 7. Mock agents

`MockAgent` implements the same `decide(observation) -> Response` interface with seeded rules driven by traits (e.g. risk_tolerance controls whether it trades with strangers). Uses:
- development without GPUs,
- deterministic tests (same seed ⇒ same event log),
- calibration scenarios with planted patterns (see [README_EMERGENCE_ENGINE](../05-research/README_EMERGENCE_ENGINE.md)),
- a non-LLM baseline condition.

Since M4 (`mock-2`) mock agents also answer invitations, vote on open proposals, and occasionally start or join groups, contribute, propose spends, offices and fees, from their own traits and observation only (`mas/agents/mock.py`). Since M6 (`mock-3`) a mock agent that sees other towns may message a contact there (senders of cross-town messages and agents named in remote board posts), propose a cross-town trade from a surplus, or post on the cross-town board; without other towns it draws nothing extra, so single-town runs are unchanged. Nothing in their rules targets a group outcome; how many groups form is observed.

Scripted *planted* behaviours (e.g. a cartel) are separate classes in `mas/agents/mock/scenarios/` and may only be used in calibration configs (`agent_kind: mock_scenario`). Validation refuses them in experiment conditions labelled `llm`.

## 8. Config keys

```yaml
agent_runtime:
  retries: 2
  min_decision_gap: 1
  backoff_ticks: 10
  wake_on: [communication.message_delivered, trade.proposal_sent, governance.proposal_created,
            world.action_rejected, economy.theft_succeeded]
clock:
  mode: free_running            # free_running | lockstep
```

## 9. Events emitted

`agent.decision_proposed`, `agent.decision_invalid`, `agent.decision_deferred`, `agent.state_updated`, `agent.goal_*`, `agent.belief_updated`, `memory.created`, `model.call_completed`.

## 10. Implementation notes

- `mas/agents/scheduler.py` — `Scheduler`: timer (interval × (1.25 − 0.5 × conscientiousness) ± jitter), urgency (`food` or `rest` need ≥ `urgent_need_threshold`), event wake-ups (`wake_on` events whose subject is the agent), `min_decision_gap`, town-wide `max_concurrent_decisions` with deferral counts giving priority. Its state is part of the town snapshot. *(M2)*
- `mas/agents/mock.py` — `MockAgent.decide(observation, rng) -> ModelResponse`: ordered, trait-driven rules (answer trade offers, eat, rest, find food, talk, propose trades, give, sell, craft, build, explore/research, make commitments, gather). Rules look only at the agent's own observation and starting knowledge. *(M2)*
- `mas/agents/runtime.py` — `AgentRuntime` *(M3)*: one asyncio task per decision cycle (at most one per agent), per-profile `max_concurrency` check before starting (otherwise `agent.decision_deferred`), `settle()` for the lockstep clock, `collect()` applies finished cycles in agent order, profile backoff, memory forgetting each `memory.forgetting.every_ticks`, and the agent part of the snapshot (minds, in-flight start ticks, backoff). Mock agents are still called directly by the town runtime.
- `mas/agents/llm.py` — `LLMAgent.run_cycle` *(M3)*: retrieval → model call(s) → validation → embedding of memory candidates → reflection when due. It changes nothing itself: the returned `CycleResult.apply` makes all subjective changes when the town collects the result, right before the commit, so state and events are always written together.
- The town runtime passes each LLM agent a `KnowledgeView` with its observation: the public map with travel times, the agent's known resource spots and recipes (starting knowledge plus what `explore`/`research` taught it) and structure costs. Agents still never read the world state.
- All randomness from `numpy.random.Generator` seeded with `(run_seed, town_id, agent_id, purpose, tick)`.

## 11. Acceptance criteria

- 10 LLM agents run 200 ticks with no human input.
- No agent has two decisions in flight.
- Killing the model server pauses only decisions; the town clock and world processes continue; decisions resume when it returns.
- With mock agents, two runs with the same seed produce byte-identical event logs (excluding wall-clock fields).

## 12. Open questions

- Should event-triggered wake-ups be limited per tick to avoid message storms dominating GPU time?
- Default clock mode for main experiments: `lockstep` is fairer, `free_running` is more realistic. Decide after the pilot.
