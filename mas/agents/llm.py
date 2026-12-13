"""LLM agents: one decision cycle (README_AGENT_LIFECYCLE §3, README_AGENT_RUNTIME §4).

``run_cycle`` does the slow, async part: memory retrieval, the model call(s), validation,
embedding new memory candidates and, when due, a reflection. It changes nothing. It returns a
:class:`CycleResult` whose ``apply`` closure makes all subjective changes; the agent runtime
calls it when the town collects the result, right before the commit, so state and events
are always written together.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel, Field, ValidationError

from mas.agents import prompts
from mas.agents.memory import Candidate, MemorySystem, Prepared
from mas.agents.mind import (
    IdGen,
    ResponseValidator,
    apply_response,
    describe_validation_error,
    note_decision,
    note_seen,
    observation_candidates,
)
from mas.contracts.actions import ActionProposal, ActionRequest, ActionType
from mas.contracts.agent import (
    KnowledgeView,
    MindState,
    ModelResponse,
    ObservationPacket,
    Traits,
    response_model_for,
)
from mas.contracts.config import TownConfig
from mas.contracts.events.catalogue import (
    DecisionInvalid,
    EndpointUnavailable,
    MemoryRetrieved,
    ModelCallCompleted,
)
from mas.contracts.events.emitted import Emitted, agent_actor, agent_subject
from mas.contracts.events.envelope import Actor
from mas.contracts.ids import SIM_EPOCH_MS, MemoryId, new_id
from mas.contracts.models import CallRecord, ChatMessage, GenerateRequest
from mas.contracts.vocabulary import agent_action_name, agent_schema
from mas.models.router import InvalidOutput, ModelRouter, Routed
from mas.models.schema import extract_json, inline_refs
from mas.rng import make_rng

Apply = Callable[[], list[Emitted]]


@dataclass
class AgentContext:
    cfg: TownConfig
    router: ModelRouter
    memory: MemorySystem
    seed: int
    town_id: str


@dataclass
class CycleResult:
    agent_id: str
    started_tick: int
    profile_id: str
    proposal: ActionProposal | None
    events: list[Emitted] = field(default_factory=list)
    apply: Apply | None = None
    prompt_version: str = prompts.DECIDE_VERSION
    latency_ms: int = 0
    lost_reason: str | None = None
    unavailable: bool = False


class Reflection(BaseModel):
    insight: str = Field(min_length=1, max_length=300)
    derived_from: list[MemoryId] = Field(min_length=1)


def call_events(agent_id: str, records: Sequence[CallRecord]) -> list[Emitted]:
    return [
        Emitted(
            "model.call_completed",
            ModelCallCompleted(agent_id=agent_id, **r.model_dump()),
            actor=Actor(kind="model", id=r.profile_id),
            subject=agent_subject(agent_id),
            visibility="observer",
        )
        for r in records
    ]


def invalid_events(agent_id: str, routed: Routed[object]) -> list[Emitted]:
    return [
        Emitted(
            "agent.decision_invalid",
            DecisionInvalid(error=i.error, attempt=i.attempt, raw_output_hash=i.raw_output_hash),
            actor=agent_actor(agent_id),
            subject=agent_subject(agent_id),
            visibility="private",
        )
        for i in routed.invalid
    ]


def proposal_id(seed: int, town_id: str, agent_id: str, started_tick: int) -> str:
    rng = make_rng(seed, town_id, agent_id, "proposal", started_tick)
    return new_id("prop", rng, SIM_EPOCH_MS + started_tick * 1000)


def situation_query(obs: ObservationPacket, mind: MindState) -> str:
    """Deterministic memory query from the observation (README_AGENT_MEMORY §5)."""
    me = obs.self_view
    parts = [f"At {me.location}, {obs.time_of_day} in {obs.season}."]
    if obs.nearby_agents:
        parts.append("Nearby: " + ", ".join(f"{n.name} {n.agent_id}" for n in obs.nearby_agents) + ".")
    pressing = [k for k, v in sorted(me.needs.items()) if v >= 0.5]
    if pressing:
        parts.append("Pressing needs: " + ", ".join(pressing) + ".")
    parts += [m.text for m in obs.inbox[:3]]
    parts += [f"Goal: {g.description}" for g in mind.goals[:3]]
    parts += [f"{r.resource} at {r.node_id}" for r in obs.visible_resources[:3]]
    return " ".join(parts)


class LLMAgent:
    kind = "llm"

    def __init__(self, agent_id: str, profile_id: str, traits: Traits, ctx: AgentContext) -> None:
        self.agent_id = agent_id
        self.profile_id = profile_id
        self.traits = traits
        self.ctx = ctx

    # ------------------------------------------------------------------ helpers
    def request(
        self, system: str, user: str, schema: dict[str, object], tick: int, purpose: str
    ) -> GenerateRequest:
        p = self.ctx.router.profiles[self.profile_id]
        seed = int(
            make_rng(self.ctx.seed, self.ctx.town_id, self.agent_id, "llm-seed", purpose, tick).integers(
                2**31
            )
        )
        return GenerateRequest(
            messages=[ChatMessage(role="system", content=system), ChatMessage(role="user", content=user)],
            json_schema=schema,
            temperature=p.temperature,
            top_p=p.top_p,
            max_tokens=p.max_output_tokens,
            seed=seed,
            timeout_s=p.timeout_s,
            context_window=p.context_window,
        )

    async def call(
        self,
        system: str,
        user: str,
        model: type[BaseModel],
        validate: Callable[[str], object],
        tick: int,
        purpose: str,
    ) -> Routed[object]:
        req = self.request(system, user, agent_schema(inline_refs(model.model_json_schema())), tick, purpose)
        return await self.ctx.router.generate(
            self.profile_id,
            req,
            validate,
            purpose=purpose,
            validation_retries=self.ctx.cfg.agent_runtime.retries,
        )

    # ------------------------------------------------------------------ the cycle
    async def run_cycle(
        self, mind: MindState, obs: ObservationPacket, knowledge: KnowledgeView, tick: int
    ) -> CycleResult:
        started = time.monotonic()
        aid = self.agent_id
        cfg = self.ctx.cfg
        memory = self.ctx.memory
        events: list[Emitted] = []
        result = CycleResult(aid, tick, self.profile_id, None)
        model_cls = response_model_for(obs.permitted_actions)

        present = {n.agent_id for n in obs.nearby_agents}
        entities = present | {m.sender for m in obs.inbox} | {obs.self_view.location}
        query = situation_query(obs, mind)
        subagent_mode = cfg.lifecycle.mode == "subagents"
        if subagent_mode and "perceiver" in cfg.subagents.enabled:
            from mas.agents.subagents import perceive

            summary, routed_p = await perceive(self, mind, obs, knowledge, tick)
            events += call_events(aid, routed_p.records) + invalid_events(aid, routed_p)
            if summary:
                query = summary
        memories, recs = await memory.retrieve(aid, query, entities, present, tick)
        events += call_events(aid, recs)

        validator = ResponseValidator(aid, model_cls, obs, mind, memories)
        response: ModelResponse | None = None
        routed: Routed[object] | None = None
        if subagent_mode:
            from mas.agents.subagents import run_pipeline

            response, sub_events, failed_unavailable = await run_pipeline(
                self, mind, obs, knowledge, memories, model_cls, validator, tick
            )
            events += sub_events
            result.prompt_version = prompts.SUBAGENTS_VERSION
            if failed_unavailable:
                return self._lost(result, events, started, "model_unavailable", unavailable=True)
        if response is None:
            system = prompts.system_prompt(knowledge, self.traits, mind, obs.permitted_actions)
            user = prompts.decide_user_prompt(knowledge, memories, mind, obs)
            routed = await self.call(system, user, model_cls, validator, tick, "decision")
            events += call_events(aid, routed.records) + invalid_events(aid, routed)
            if subagent_mode:
                result.prompt_version = prompts.DECIDE_VERSION + "(fallback)"
            if routed.unavailable:
                return self._lost(result, events, started, "model_unavailable", unavailable=True)
            if routed.value is None and not routed.invalid:
                return self._lost(result, events, started, f"model_error: {routed.error}")
            response = routed.value if isinstance(routed.value, ModelResponse) else None

        # memory candidates: from the observation, then from the model (embedded now, stored at apply)
        cands: list[Candidate] = observation_candidates(obs, mind)
        prepared, recs = await memory.prepare(cands)
        events += call_events(aid, recs)

        reflection: list[Prepared] = []
        if response is not None and self._reflection_due(mind):
            reflection, refl_events = await self._reflect(mind, knowledge, tick)
            events += refl_events

        if response is not None and response.decision.action is not None:
            req: ActionRequest = response.decision.action
            intent = (
                response.decision.intent_summary or req.intent_summary or agent_action_name(req.action_type)
            )
        else:
            why = "No usable decision; waiting." if response is None else response.decision.intent_summary
            req = ActionRequest(action_type=ActionType.WAIT, intent_summary=why)
            intent = why or "wait"
        pid = proposal_id(self.ctx.seed, self.ctx.town_id, aid, tick)
        result.proposal = ActionProposal(
            proposal_id=pid,
            agent_id=aid,
            action_type=req.action_type,
            target_id=req.target_id,
            parameters=req.parameters,
            intent_summary=req.intent_summary or intent[:200],
            related_goal_ids=[response.plan.goal_id]
            if response and response.plan and response.plan.goal_id
            else [],
            decision_started_tick=tick,
            submitted_tick=tick,
        )

        model_prepared: list[Prepared] = []
        if response is not None:
            # model candidates are embedded here; belief-archive candidates come from apply_response
            model_cands = [
                Candidate(
                    summary=c.summary, type=c.type, importance_hint=c.importance_hint, entities=c.entities
                )
                for c in response.memory_candidates
            ]
            model_prepared, recs = await memory.prepare(model_cands)
            events += call_events(aid, recs)

        retrieved_ids = [m.memory_id for m in memories]

        def apply() -> list[Emitted]:
            out: list[Emitted] = []
            ids = IdGen(self.ctx.seed, self.ctx.town_id, mind, tick)
            note_seen(mind, obs)
            if response is not None:
                evs, extra = apply_response(mind, response, obs, tick, cfg, ids)
                out += evs
                # beliefs pushed out by the cap become memories without an embedding call
                archived = [Prepared(c, None) for c in extra]
            else:
                archived = []
            memory.touch(aid, retrieved_ids, tick)
            if cfg.memory.log_retrievals and retrieved_ids:
                out.append(
                    Emitted(
                        "memory.retrieved",
                        MemoryRetrieved(memory_ids=retrieved_ids, decision_started_tick=tick),
                        actor=agent_actor(aid),
                        subject=agent_subject(aid),
                        visibility="observer",
                    )
                )
            evs, _, total = memory.insert(aid, prepared + model_prepared + archived, tick)
            out += evs
            mind.cycles += 1
            mind.importance_since_reflection += total
            if reflection:
                evs, _, _ = memory.insert(aid, reflection, tick)
                out += evs
                mind.last_reflection_cycle = mind.cycles
                mind.importance_since_reflection = 0.0
            note_decision(mind, pid, intent[:120], tick)
            return out

        result.events = events
        result.apply = apply
        result.latency_ms = int((time.monotonic() - started) * 1000)
        return result

    def _lost(
        self,
        result: CycleResult,
        events: list[Emitted],
        started: float,
        reason: str,
        *,
        unavailable: bool = False,
    ) -> CycleResult:
        if unavailable:
            p = self.ctx.router.profiles[self.profile_id]
            events.append(
                Emitted(
                    "model.endpoint_unavailable",
                    EndpointUnavailable(profile_id=p.id, endpoint=p.endpoint or p.provider, error=reason),
                    actor=Actor(kind="model", id=p.id),
                    visibility="observer",
                )
            )
        result.events = events
        result.lost_reason = reason[:200]
        result.unavailable = unavailable
        result.latency_ms = int((time.monotonic() - started) * 1000)
        return result

    # ------------------------------------------------------------------ reflection (README_AGENT_MEMORY §6)
    def _reflection_due(self, mind: MindState) -> bool:
        rc = self.ctx.cfg.memory.reflection
        return (mind.cycles + 1 - mind.last_reflection_cycle) >= rc.interval_cycles or (
            mind.importance_since_reflection >= rc.threshold
        )

    async def _reflect(
        self, mind: MindState, knowledge: KnowledgeView, tick: int
    ) -> tuple[list[Prepared], list[Emitted]]:
        rc = self.ctx.cfg.memory.reflection
        source = self.ctx.memory.recent_important(self.agent_id, 8)
        if len(source) < 2:
            return [], []
        allowed = {m.memory_id for m in source}
        out_model = _reflection_model(rc.max_per_reflection)

        def validate(text: str) -> list[Reflection]:
            try:
                data = extract_json(text)
            except ValueError as exc:
                raise InvalidOutput(str(exc)) from None
            try:
                parsed = out_model.model_validate(data)
            except ValidationError as exc:
                raise InvalidOutput(describe_validation_error(exc)) from None
            refl: list[Reflection] = parsed.reflections  # type: ignore[attr-defined]
            bad = sorted({d for r in refl for d in r.derived_from} - allowed)
            if bad:
                raise InvalidOutput(f"derived_from must cite the memories shown: {', '.join(bad[:5])}")
            return refl

        system, user = prompts.reflect_prompts(knowledge.display_name, source, mind, rc.max_per_reflection)
        routed = await self.call(system, user, out_model, validate, tick, "reflection")
        events = call_events(self.agent_id, routed.records)
        if not isinstance(routed.value, list) or not routed.value:
            return [], events
        cands = [
            Candidate(
                summary=r.insight,
                type="reflection",
                importance_hint=0.7,
                source="reflection",
                derived_from=sorted(set(r.derived_from)),
            )
            for r in routed.value
        ]
        prepared, recs = await self.ctx.memory.prepare(cands)
        return prepared, events + call_events(self.agent_id, recs)


def _reflection_model(max_items: int) -> type[BaseModel]:
    from pydantic import create_model

    return create_model(
        "ReflectionOutput",
        reflections=(list[Reflection], Field(default_factory=list, max_length=max_items)),
    )
