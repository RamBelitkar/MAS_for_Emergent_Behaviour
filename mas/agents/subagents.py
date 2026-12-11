"""Subagent mode: one agent's thinking split into several model calls (README_AGENT_SUBAGENTS).

A fixed DAG per cycle: perceiver -> (memory retrieval) -> belief updater + social reasoner
(concurrently) -> goal manager -> planner -> actor. Subagents have no identity, memory or
ability to act; they see only the agent's observation and retrieved memories. Their outputs
are merged into one :class:`ModelResponse` and checked by the same validator as single-call
mode. If any step fails, the cycle falls back to single-call mode.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field, ValidationError, create_model

from mas.agents import prompts
from mas.agents.mind import ResponseValidator, describe_validation_error
from mas.contracts.agent import (
    BeliefUpdate,
    GoalUpdate,
    KnowledgeView,
    MemoryCandidate,
    MemoryRecord,
    MindState,
    ModelResponse,
    ObservationPacket,
    Plan,
    RelationshipAssessment,
)
from mas.contracts.base import Contract
from mas.contracts.events.emitted import Emitted
from mas.models.router import InvalidOutput, Routed
from mas.models.schema import extract_json

if TYPE_CHECKING:
    from mas.agents.llm import LLMAgent


class PerceiverOut(Contract):
    situation_summary: str = Field(min_length=1, max_length=300)


class BeliefsOut(Contract):
    belief_updates: list[BeliefUpdate] = Field(default_factory=list)


class SocialOut(Contract):
    relationship_assessments: list[RelationshipAssessment] = Field(default_factory=list)


class GoalsOut(Contract):
    goal_updates: list[GoalUpdate] = Field(default_factory=list)


class PlanOut(Contract):
    plan: Plan | None = None


TASKS: dict[str, str] = {
    "perceiver": "Say in one or two sentences what matters most in your situation now."
    ' JSON: {"situation_summary": "..."}',
    "belief_updater": 'Update your beliefs from what you see and remember. JSON: {"belief_updates": [...]}',
    "social_reasoner": "Give your view of people you have met or see now."
    ' JSON: {"relationship_assessments": [...]}',
    "goal_manager": 'Create or revise your goals. JSON: {"goal_updates": [...]}',
    "planner": "Write up to 5 short next steps for your most important goal."
    ' JSON: {"plan": {...}} or {"plan": null}',
    "actor": 'Choose one thing to do now. JSON: {"decision": {...}, "memory_candidates": [...]}',
}
GUIDE = prompts.RESPONSE_GUIDE.split("\n", 1)[1]  # field descriptions without the opening sentence


def _parser(model: type[BaseModel]) -> Any:
    def parse(text: str) -> BaseModel:
        try:
            data = extract_json(text)
        except ValueError as exc:
            raise InvalidOutput(str(exc)) from None
        if not isinstance(data, dict):
            raise InvalidOutput("the answer must be one JSON object")
        try:
            return model.model_validate(data)
        except ValidationError as exc:
            raise InvalidOutput(describe_validation_error(exc)) from None

    return parse


async def _step(
    agent: LLMAgent,
    name: str,
    model: type[BaseModel],
    mind: MindState,
    obs: ObservationPacket,
    knowledge: KnowledgeView,
    memories: Sequence[MemoryRecord],
    so_far: dict[str, Any],
    tick: int,
) -> Routed[object]:
    guide = f"Field formats:\n{GUIDE}\n\nYour task now: {TASKS[name]}"
    system = prompts.system_prompt(knowledge, agent.traits, mind, obs.permitted_actions, guide=guide)
    user = prompts.context_block(knowledge, memories, mind, obs)
    if so_far:
        user += "\n\nEarlier this turn you noted:\n" + json.dumps(so_far, separators=(",", ":"))
    user += f"\n\n{TASKS[name]}"
    return await agent.call(system, user, model, _parser(model), tick, f"subagent:{name}")


async def perceive(
    agent: LLMAgent, mind: MindState, obs: ObservationPacket, knowledge: KnowledgeView, tick: int
) -> tuple[str | None, Routed[object]]:
    routed = await _step(agent, "perceiver", PerceiverOut, mind, obs, knowledge, [], {}, tick)
    value = routed.value
    return (value.situation_summary if isinstance(value, PerceiverOut) else None), routed


async def run_pipeline(
    agent: LLMAgent,
    mind: MindState,
    obs: ObservationPacket,
    knowledge: KnowledgeView,
    memories: Sequence[MemoryRecord],
    model_cls: type[ModelResponse],
    validator: ResponseValidator,
    tick: int,
) -> tuple[ModelResponse | None, list[Emitted], bool]:
    """Returns (merged response or None to fall back, events, endpoint unavailable)."""
    from mas.agents.llm import call_events, invalid_events

    cfg = agent.ctx.cfg.subagents
    enabled = set(cfg.enabled) | {"actor"}
    events: list[Emitted] = []
    so_far: dict[str, Any] = {}

    def account(routed: Routed[object]) -> bool:
        events.extend(call_events(agent.agent_id, routed.records) + invalid_events(agent.agent_id, routed))
        return routed.value is not None

    async def run(name: str, model: type[BaseModel]) -> Routed[object]:
        return await _step(agent, name, model, mind, obs, knowledge, memories, dict(so_far), tick)

    parallel: list[tuple[str, type[BaseModel]]] = []
    if "belief_updater" in enabled:
        parallel.append(("belief_updater", BeliefsOut))
    social_input = bool(obs.inbox or obs.nearby_agents or obs.open_trades)
    if "social_reasoner" in enabled and (social_input or not cfg.skip_social_if_empty):
        parallel.append(("social_reasoner", SocialOut))
    results = await asyncio.gather(*(run(n, m) for n, m in parallel))
    for (_, _), routed in zip(parallel, results, strict=True):
        if routed.unavailable:
            account(routed)
            return None, events, True
        if not account(routed):
            return None, events, False
        assert isinstance(routed.value, BaseModel)
        so_far.update(routed.value.model_dump(mode="json"))

    sequence: list[tuple[str, type[BaseModel]]] = []
    if "goal_manager" in enabled:
        sequence.append(("goal_manager", GoalsOut))
    replan = (
        not cfg.replan_only_on_change
        or mind.plan is None
        or any(o.result != "accepted" for o in obs.outcomes)
    )
    if "planner" in enabled and replan:
        sequence.append(("planner", PlanOut))
    decision_type = model_cls.model_fields["decision"].annotation
    assert decision_type is not None
    actor_model: type[BaseModel] = create_model(
        "ActorOut",
        __base__=Contract,
        decision=(decision_type, ...),
        memory_candidates=(list[MemoryCandidate], Field(default_factory=list, max_length=5)),
    )
    sequence.append(("actor", actor_model))
    for name, model in sequence:
        routed = await run(name, model)
        if routed.unavailable:
            account(routed)
            return None, events, True
        if not account(routed):
            return None, events, False
        assert isinstance(routed.value, BaseModel)
        so_far.update(routed.value.model_dump(mode="json", exclude_none=name != "planner"))

    if so_far.get("plan") is None:
        so_far.pop("plan", None)
    try:
        merged = validator.check(model_cls.model_validate(so_far))
    except (ValidationError, InvalidOutput):
        return None, events, False
    return merged, events, False
