# Agent Roles, Identity and Life Cycle --- README

## 1. Purpose

This document defines what each LLM-based agent does to behave as a
persistent member of a virtual society.

An agent must not be a scripted character that waits for a user command.
It should continuously perceive its world, maintain an internal state,
form goals, make decisions, interact with others, experience
consequences and retain memories.

The society must not instruct agents to produce a target group behaviour
such as cooperation, conformity, collusion or competition. Those
patterns should be possible outcomes of local rules, incentives,
information, relationships and interactions---not prewritten outcomes.

## 2. What "alive" means in this simulation

An agent is considered active when it has:

1.  A persistent identity.
2.  A location and a view of its surroundings.
3.  Needs or priorities that can change over time.
4.  Beliefs and knowledge that may be incomplete or incorrect.
5.  Personal goals that it can create, revise, abandon or pursue.
6.  Relationships and a social history with other agents.
7.  Memory of selected past experiences.
8.  The ability to communicate and take permitted actions.
9.  A state that changes as a consequence of the world.
10. A recurring decision cycle that continues without a human prompting
    every action.

"Alive" does not mean the LLM must be called continuously. The runtime
schedules decision opportunities based on events, time, urgency and
resource limits. Between LLM calls, the simulation can update
deterministic world processes such as time, resource consumption and
environmental changes.

## 3. Agent identity

Every agent needs a stable identity independent of the model currently
powering it.

Example:

``` json
{
  "agent_id": "agent-town-a-014",
  "town_id": "town-a",
  "display_name": "Mira",
  "role_id": "resident.generalist",
  "model_profile_id": "model-profile-a2",
  "status": "active",
  "created_at_tick": 0
}
```

### Identity fields

  -----------------------------------------------------------------------
  Field                               Meaning
  ----------------------------------- -----------------------------------
  `agent_id`                          Globally unique agent identifier

  `town_id`                           Town that owns the agent's local
                                      state

  `display_name`                      Name shown in the simulation

  `role_id`                           Current role or capability profile

  `model_profile_id`                  Configured LLM/model adapter
                                      assignment

  `status`                            Active, resting, unavailable,
                                      deceased/removed if the world
                                      supports it

  `created_at_tick`                   Simulation tick when the agent
                                      entered the world
  -----------------------------------------------------------------------

The model is not the agent's identity. An agent's identity, memory and
relationships should survive a model-provider change, unless an
experiment explicitly resets them.

## 4. Role IDs

Roles describe capabilities or social functions. They should not force
an agent to perform the same action forever. Agents may hold more than
one capability, change roles, learn skills or take on responsibilities
through interaction.

Suggested initial role IDs:

  -------------------------------------------------------------------------
  Role ID                   Description             Example capabilities
  ------------------------- ----------------------- -----------------------
  `resident.generalist`     General town resident   Observe, communicate,
                                                    gather information,
                                                    perform basic permitted
                                                    actions

  `specialist.gatherer`     Finds and collects      Explore, inspect
                            available resources     resource locations,
                                                    gather

  `specialist.builder`      Constructs or repairs   Inspect plans, request
                            structures              materials, build or
                                                    repair

  `specialist.researcher`   Investigates questions  Experiment, compare
                            and develops knowledge  evidence, document
                                                    findings

  `specialist.trader`       Exchanges resources     Assess offers,
                            with other agents or    negotiate, propose and
                            towns                   confirm trades

  `specialist.caretaker`    Provides care and       Identify needs, offer
                            support                 assistance, coordinate
                                                    supplies

  `specialist.scout`        Explores and reports on Travel, observe, map
                            surroundings            and report

  `social.mediator`         Helps resolve           Hear positions, propose
                            disagreements when      compromises, facilitate
                            chosen or accepted      discussion

  `social.organizer`        Coordinates voluntary   Share plans, invite
                            group activity          participants, track
                                                    commitments
  -------------------------------------------------------------------------

These are initial capability profiles, not a fixed social hierarchy. Do
not create a mandatory leader role unless the experimental design
explicitly studies formal authority. Leadership, influence and informal
status may emerge from agent interactions.

### Role assignment principles

-   Assign a starting role or skill profile, not a complete life script.
-   Separate role capabilities from personal goals.
-   Let agents acquire skills and take on additional roles through
    world-supported processes.
-   Keep role changes in the event log.
-   Do not give every agent identical expertise or information.
-   Avoid making a role itself prescribe the research outcome.

## 5. Agent internal state

Each agent should maintain a structured state. Start small and expand
only when the simulation needs it.

``` json
{
  "identity": {
    "agent_id": "agent-town-a-014",
    "town_id": "town-a",
    "role_ids": ["resident.generalist", "specialist.gatherer"]
  },
  "physical_state": {
    "location_id": "district-north",
    "energy": 0.78,
    "health": 0.94,
    "inventory": {
      "food": 4,
      "wood": 2
    }
  },
  "needs": {
    "food": 0.35,
    "safety": 0.50,
    "belonging": 0.20,
    "knowledge": 0.65
  },
  "personal_goals": [
    {
      "goal_id": "goal-001",
      "description": "Find reliable information about the northern resource area",
      "priority": 0.7,
      "status": "active"
    }
  ],
  "beliefs": [],
  "skills": {
    "gathering": 0.4,
    "negotiation": 0.2
  },
  "relationships": [],
  "working_memory": [],
  "long_term_memory_refs": [],
  "current_activity": "idle",
  "last_decision_tick": 12
}
```

Possible state categories:

-   **Needs:** survival, safety, belonging, curiosity, achievement or
    other world-relevant pressures.
-   **Goals:** short-term intentions and longer-term objectives.
-   **Beliefs:** what the agent currently thinks is true, with evidence
    and confidence.
-   **Knowledge:** information learned from observation, messages or
    experiments.
-   **Skills:** capabilities that can improve or decline.
-   **Relationships:** trust, familiarity, past cooperation, conflict
    and outstanding commitments.
-   **Memory:** selected experiences, outcomes and lessons.
-   **Physical/world state:** location, health, energy, inventory and
    current activity.

Do not make every field an LLM-generated value. The World Engine should
own objective values such as inventory, location and resource
quantities. The agent can interpret observations and propose changes to
its subjective beliefs, goals and intentions.

## 6. The continuous agent life cycle

The core cycle is:

``` text
WORLD EVENTS / SCHEDULE
          |
          v
      1. PERCEIVE
          |
          v
  2. UPDATE INTERNAL STATE
          |
          v
      3. FORM GOALS
          |
          v
       4. PLAN
          |
          v
       5. DECIDE
          |
          v
  6. PROPOSE STRUCTURED ACTION
          |
          v
   WORLD ENGINE VALIDATES
       /           \
   REJECT          ACCEPT
     |                |
     v                v
 LEARN RESULT     APPLY ACTION
     |                |
     └──────┬─────────┘
            v
     7. INTERACT / RESPOND
            |
            v
       8. REMEMBER
            |
            v
    WAIT FOR NEXT TRIGGER
            |
            └──────────► REPEAT
```

### Step 1 --- Perceive

The runtime provides an observation packet, not the entire hidden state
of the world.

The packet may contain:

-   Agent's current location and objective physical condition.
-   Visible nearby agents and public actions.
-   Available resources and relevant environmental conditions.
-   Messages addressed to the agent.
-   Recent local events.
-   Relevant public rules.
-   A limited set of memories retrieved for the current situation.

Agents should have partial information. Do not give every agent a global
omniscient view unless the experiment specifically requires it.

### Step 2 --- Update internal state

The LLM interprets the observation and can propose updates to:

-   Beliefs and confidence.
-   Perceived needs and priorities.
-   Relationship assessments.
-   Knowledge and uncertainty.
-   Current intentions.

The runtime validates and stores permitted subjective updates. Objective
world facts remain owned by the World Engine.

### Step 3 --- Form or revise goals

The agent considers what matters to it now. Goals can come from:

-   Unmet needs.
-   Existing personal ambitions.
-   New opportunities.
-   Promises or commitments.
-   Messages and social interactions.
-   Unexpected environmental changes.
-   Previous successes or failures.

The agent may keep pursuing a goal, change its priority, create a new
goal or abandon an old one. Do not assign a single fixed goal to every
agent of the same role.

### Step 4 --- Plan

The agent considers possible actions and their likely consequences.
Plans should account for:

-   Available resources and capabilities.
-   Time and travel constraints.
-   Relevant rules.
-   Uncertainty and incomplete information.
-   Possible responses from other agents.
-   Short-term and longer-term consequences.

The plan can be brief and structured. The system does not need to store
private chain-of-thought.

### Step 5 --- Decide

The agent selects one next action, chooses to communicate, or decides to
wait. Doing nothing can be a valid decision when no action is useful or
the agent needs to conserve resources.

### Step 6 --- Propose an action

The LLM returns a structured action proposal. Example:

``` json
{
  "agent_id": "agent-town-a-014",
  "action_type": "resource.gather",
  "target_id": "resource-node-north-02",
  "parameters": {
    "resource": "wood",
    "quantity": 1
  },
  "intent_summary": "Collect wood for a possible repair.",
  "related_goal_ids": ["goal-001"]
}
```

The World Engine validates the action against actual state and rules.
The agent must not be allowed to invent resources, teleport, edit
another agent's memory or bypass permissions.

### Step 7 --- Apply and observe the result

The World Engine returns an outcome such as:

-   Accepted and completed.
-   Accepted but partially completed.
-   Rejected due to a rule or resource constraint.
-   Failed due to an environmental condition.
-   Pending because another agent must respond.

The result becomes a new observation or event for the agent. Failure is
part of the agent's experience and can change future decisions.

### Step 8 --- Interact

Agents can:

-   Send messages.
-   Ask questions.
-   Share or withhold information.
-   Make requests and offers.
-   Negotiate.
-   Cooperate or compete.
-   Form voluntary groups.
-   Disagree, refuse or disengage.

Communication should be an action with a recipient, channel and message
payload. Avoid automatically broadcasting every private thought to all
agents.

### Step 9 --- Remember and learn

Not every event should be stored permanently. The agent should select
useful experiences based on relevance, novelty, consequence, repetition
and future value.

A memory record can include:

``` json
{
  "memory_id": "mem-0091",
  "agent_id": "agent-town-a-014",
  "memory_type": "social_experience",
  "simulation_tick": 91,
  "summary": "A previous trade proposal with agent-b-003 was rejected because the offered quantity was too low.",
  "entities": ["agent-b-003"],
  "importance": 0.65,
  "confidence": 0.9,
  "source_event_ids": ["evt-1842"]
}
```

Memory types can include episodic experiences, learned facts, social
history, skills and active commitments. Retrieval should be selective;
sending the entire memory store to the LLM every turn is inefficient and
can exceed context limits.

## 7. What the LLM should do versus what the engine should do

  Responsibility                                     LLM agent               Simulation/runtime
  -------------------------------- --------------------------- --------------------------------
  Interpret observations                                   Yes            Supplies observations
  Form personal goals                                      Yes   Stores and validates structure
  Choose an action                                         Yes   Schedules decision opportunity
  Generate a message                                       Yes            Routes and records it
  Decide what it believes                                  Yes   Stores subjective belief state
  Set actual inventory                                      No                              Yes
  Change actual location                     Proposes movement            Validates and applies
  Create resources from nothing                             No                               No
  Enforce world rules                                       No                              Yes
  Validate trades                    Proposes offer/acceptance              Applies transaction
  Persist events                     No direct database access                              Yes
  Detect society-level emergence                            No      Observation/analysis system

This separation prevents the LLM from becoming the source of truth for
the simulation.

## 8. Town-level life and scheduling

A town needs its own recurring processes:

-   Advance the simulation clock.
-   Update environment and resource regeneration/consumption.
-   Process travel and action durations.
-   Deliver messages and pending responses.
-   Schedule agents whose actions are due.
-   Apply validated actions.
-   Update town state and emit events.
-   Save checkpoints.

Agents do not all need to call their LLM at the same instant. Use an
event-driven scheduler with configurable decision intervals, urgency and
concurrency limits. This reduces inference load and creates more natural
variation in activity.

A town should remain active when no human is watching it. The operator
must be able to pause, resume and safely stop a run. Persist state
before shutdown.

## 9. Subagents and role diversity

There are two distinct forms of diversity:

1.  **Model diversity:** different LLM models or versions assigned to
    different agents or towns.
2.  **Agent diversity:** different identities, knowledge, needs, goals,
    memories, skills, relationships and decision histories.

Different model assignments do not automatically create meaningful
social diversity. Agent state and experience must also differ.

The system should support model assignment at the agent level through
`model_profile_id`. This permits either one model shared by several
agents or a different model per agent, depending on the hardware and
experimental configuration. Do not assume that all subagents in one PC
must share a model.

## 10. Emergence: what should be observed, not hard-coded

Potential group-level patterns include:

### Potentially beneficial

-   Voluntary cooperation.
-   Division of labour.
-   Shared conventions.
-   Mutual aid.
-   Knowledge exchange.
-   Error correction through disagreement.
-   Stable resource exchange.

### Potentially harmful

-   Unsupported opinion convergence.
-   Conformity and suppression of dissent.
-   Collusion.
-   Error propagation.
-   Overdependence on influential agents.
-   Loss of knowledge or strategy diversity.
-   Resource monopolization.

These are analysis categories, not agent instructions. Do not write
prompts such as "make the town cooperate" or "cause groupthink."
Configure local rules, incentives, communication access and information
distribution, then observe what happens.

Agreement alone is not proof of conformity. A detector should examine
temporal changes, initial positions, evidence received, interaction
paths and whether dissenting information was ignored.

## 11. Agent decision prompt contract

The runtime should construct a prompt from stable identity, current
observation, relevant memories and permitted actions. Keep the output
contract strict.

Illustrative instruction:

``` text
You are an autonomous resident of a simulated town.

Make decisions using:
- your own identity and current state,
- the observation supplied for this decision,
- relevant memories,
- your current goals,
- the town's public rules and available action definitions.

You do not have access to facts that are not present in your observation or memory.
Do not invent resources, events, permissions or other agents' private thoughts.
You may cooperate, compete, negotiate, disagree, refuse or wait.
Do not follow a group outcome merely because it is expected.
Choose an action that makes sense from your current perspective.

Return only a valid object matching the supplied response schema.
```

This is a baseline contract, not the final system prompt. Agent-specific
identity, goals, memories, knowledge and role capabilities are added as
structured context. Avoid embedding desired emergent outcomes in the
prompt.

### Example response schema

``` json
{
  "state_updates": {
    "belief_updates": [],
    "goal_updates": [],
    "relationship_updates": []
  },
  "decision": {
    "decision_type": "act",
    "action": {
      "action_type": "communication.send",
      "target_id": "agent-town-a-006",
      "parameters": {
        "message": "Do you know whether the eastern path is safe?"
      }
    },
    "intent_summary": "Ask another resident for information about the eastern path."
  },
  "memory_candidates": []
}
```

Validate every response. If the output is invalid, retry within a strict
limit or record a failed decision and schedule another opportunity.
Never execute malformed model output.

## 12. Event logging for research

Record observable behaviour, not hidden chain-of-thought.

Useful event types include:

-   `agent.spawned`
-   `agent.state_updated`
-   `agent.goal.created`
-   `agent.goal.completed`
-   `agent.goal.abandoned`
-   `agent.observation.received`
-   `agent.decision.proposed`
-   `world.action.accepted`
-   `world.action.rejected`
-   `communication.message_sent`
-   `communication.message_received`
-   `relationship.updated`
-   `memory.created`
-   `trade.proposed`
-   `trade.accepted`
-   `trade.rejected`
-   `town.resource_changed`
-   `town.environment_changed`

Each event should include stable IDs, simulation tick, town ID, agent ID
where applicable, event type, payload and causal references.

## 13. First working prototype

Start with a deliberately small world:

-   One town.
-   5--10 agents.
-   A small map with a few resource locations.
-   A limited resource set, such as food, wood and tools.
-   A few simple needs and personal goals.
-   Movement, gathering, communication and trade actions.
-   Persistent memory and event logging.
-   One model adapter initially, with model assignment configurable per
    agent.

The first milestone is not a beautiful town or sophisticated economy. It
is proving that agents can repeatedly perceive, decide, act, receive
consequences, remember and continue without human prompting.

After this works, add a second town, network communication, model
heterogeneity and the monitoring station.

## 14. Minimum acceptance criteria

The agent system is ready for multi-town experiments when:

-   Agents retain identity and state across application restarts.
-   Agents can act without a human manually prompting each turn.
-   Different agents can reach different decisions from different
    information and histories.
-   LLM actions are structured and validated by the World Engine.
-   Failed actions have consequences and are recorded.
-   Agents can communicate and maintain social histories.
-   Goals and memories can change over time.
-   The town continues to evolve while the UI is not being actively
    used.
-   Events can be reconstructed for analysis.
-   Monitoring does not alter agent behaviour in passive mode.

## 15. Core principle

**An agent is not alive because it speaks frequently. It behaves as a
persistent member of the society because it has continuity, needs,
goals, partial knowledge, memory, relationships, agency and
consequences.**

The LLM supplies context-sensitive judgement. The runtime supplies
continuity. The World Engine supplies rules and consequences. Emergent
behaviour arises from their repeated interaction.
