"""Agent Runtime for LLM agents (README_AGENT_RUNTIME §4-6).

Starts decision cycles as asyncio tasks (at most one in flight per agent), enforces each
profile's ``max_concurrency``, collects finished cycles and applies their subjective changes,
backs off profiles whose server is down, runs memory forgetting, and holds the agent part of
the town snapshot. It never touches the world state: input is observations and knowledge
views from the town runtime, output is proposals and events.
"""

from __future__ import annotations

import asyncio
import re
import traceback
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import Field

from mas.agents.llm import AgentContext, CycleResult, LLMAgent
from mas.agents.memory import Embedder, MemorySystem
from mas.contracts.agent import (
    AgentBundle,
    Belief,
    BeliefUpdate,
    Goal,
    KnowledgeView,
    MemoryRecord,
    MindState,
    ObservationPacket,
    Traits,
)
from mas.contracts.base import Contract
from mas.contracts.config import TownConfig
from mas.contracts.events.catalogue import DecisionLost, ErrorLogged, ModelProfileDescribed
from mas.contracts.events.emitted import Emitted, agent_actor, agent_subject
from mas.contracts.events.envelope import Actor
from mas.contracts.ids import SIM_EPOCH_MS, new_id
from mas.models.router import AdapterFactory, ModelRouter
from mas.rng import make_rng

TOWN = Actor(kind="town")
_EVIDENCE = re.compile(r"^[a-z]+-[0-9A-Z]{26}$")


class AgentRuntimeState(Contract):
    """Agent-side part of the town snapshot."""

    minds: dict[str, MindState] = Field(default_factory=dict)
    in_flight: dict[str, int] = Field(default_factory=dict)  # agent -> decision_started_tick
    backoff_until: dict[str, int] = Field(default_factory=dict)  # profile -> tick


@dataclass
class InFlight:
    task: asyncio.Task[CycleResult]
    started_tick: int
    profile_id: str


class AgentRuntime:
    def __init__(
        self,
        cfg: TownConfig,
        seed: int,
        town_id: str,
        agents: Mapping[str, tuple[str, Traits]],  # agent_id -> (model profile, traits)
        state: AgentRuntimeState | None = None,
        router: ModelRouter | None = None,
        adapter_factory: AdapterFactory | None = None,
    ) -> None:
        self.cfg = cfg
        self.seed = seed
        self.town_id = town_id
        self.state = state or AgentRuntimeState()
        self.router = router or ModelRouter(cfg.model_profiles, adapter_factory)
        self.memory = MemorySystem(
            cfg.memory, Embedder(self.router, cfg.memory.embedding_profile), seed, town_id
        )
        ctx = self.ctx = AgentContext(cfg, self.router, self.memory, seed, town_id)
        self.agents = {aid: LLMAgent(aid, pid, traits, ctx) for aid, (pid, traits) in sorted(agents.items())}
        for aid in self.agents:
            self.state.minds.setdefault(aid, MindState(agent_id=aid))
        self._flight: dict[str, InFlight] = {}

    # ------------------------------------------------------------------ persistence
    def snapshot(self) -> dict[str, Any]:
        self.state.in_flight = {a: f.started_tick for a, f in sorted(self._flight.items())}
        return self.state.model_dump(mode="json")

    def load_memories(self, records: list[MemoryRecord], vectors: dict[str, Any]) -> None:
        self.memory.load(records, vectors)

    def take_dirty_memories(self) -> tuple[list[MemoryRecord], list[tuple[str, str, bytes]]]:
        return self.memory.take_dirty()

    # ------------------------------------------------------------------ migration (M6)
    def export_agent(self, agent_id: str, bundle: AgentBundle) -> AgentBundle:
        """Add the agent's subjective state to a migration bundle and forget it here."""
        mind = self.state.minds.pop(agent_id, None)
        self.agents.pop(agent_id, None)
        bank = self.memory.banks.pop(agent_id, None)
        if mind is None:
            return bundle
        return bundle.model_copy(
            update={
                "beliefs": [
                    BeliefUpdate(
                        op="upsert",
                        proposition=b.proposition,
                        confidence=b.confidence,
                        evidence_refs=[r for r in b.evidence_refs if _EVIDENCE.match(r)],
                    )
                    for b in mind.beliefs
                ],
                "goals": [g.model_dump(mode="json") for g in mind.goals],
                "assessments": list(mind.assessments.values()),
                "memories": sorted(bank.active(), key=lambda m: m.memory_id) if bank else [],
            }
        )

    def import_agent(self, bundle: AgentBundle, profile_id: str, tick: int) -> None:
        """Take in an agent that arrived from another town, with its memories, beliefs and goals."""
        aid = bundle.identity.agent_id
        rng = make_rng(self.seed, self.town_id, aid, "arrival", tick)
        mind = MindState(
            agent_id=aid,
            beliefs=[
                Belief(
                    belief_id=new_id("blf", rng, SIM_EPOCH_MS + tick * 1000),
                    proposition=b.proposition,
                    confidence=b.confidence,
                    evidence_refs=list(b.evidence_refs),
                    updated_tick=tick,
                )
                for b in bundle.beliefs
                if b.op == "upsert"
            ],
            goals=[Goal.model_validate(g) for g in bundle.goals],
            assessments={a.agent_id: a for a in bundle.assessments},
        )
        self.state.minds[aid] = mind
        self.agents[aid] = LLMAgent(aid, profile_id, bundle.traits, self.ctx)
        self.memory.adopt([m.model_copy(update={"embedding_ref": None}) for m in bundle.memories])

    def recover(self) -> list[Emitted]:
        """After a restart: decisions that were in flight at the crash are lost (README_FAULT_TOLERANCE)."""
        events = [
            Emitted(
                "agent.decision_lost",
                DecisionLost(
                    reason="town restarted while the decision was in flight", decision_started_tick=t
                ),
                actor=agent_actor(aid),
                subject=agent_subject(aid),
                visibility="private",
            )
            for aid, t in sorted(self.state.in_flight.items())
        ]
        self.state.in_flight = {}
        return events

    async def describe(self) -> list[Emitted]:
        """Record what each model server reports (README_AGENT_MODEL_ROUTING §8)."""
        used = {pid for pid, _ in ((a.profile_id, a) for a in self.agents.values())}
        if self.cfg.memory.embedding_profile:
            used.add(self.cfg.memory.embedding_profile)
        infos = await self.router.describe(sorted(used))
        return [
            Emitted(
                "model.profile_described",
                ModelProfileDescribed(**info.model_dump()),
                actor=Actor(kind="model", id=info.profile_id),
                visibility="observer",
            )
            for info in infos
        ]

    # ------------------------------------------------------------------ scheduling helpers
    def in_flight(self) -> set[str]:
        return set(self._flight)

    def in_flight_ticks(self) -> dict[str, int]:
        return {a: f.started_tick for a, f in sorted(self._flight.items())}

    def profile_of(self, agent_id: str) -> str:
        return self.agents[agent_id].profile_id

    def blocked(self, agent_id: str, tick: int) -> bool:
        """In flight already, or its profile is backing off after the server went away."""
        if agent_id in self._flight:
            return True
        return self.state.backoff_until.get(self.profile_of(agent_id), -1) > tick

    def has_capacity(self, agent_id: str) -> bool:
        pid = self.profile_of(agent_id)
        busy = sum(1 for f in self._flight.values() if f.profile_id == pid)
        return busy < self.cfg.model_profiles[pid].max_concurrency

    # ------------------------------------------------------------------ cycles
    def start(self, agent_id: str, obs: ObservationPacket, knowledge: KnowledgeView, tick: int) -> None:
        if agent_id in self._flight:
            raise RuntimeError(f"{agent_id} already has a decision in flight")
        agent = self.agents[agent_id]
        mind = self.state.minds[agent_id]
        task = asyncio.get_running_loop().create_task(self._guarded(agent, mind, obs, knowledge, tick))
        self._flight[agent_id] = InFlight(task, tick, agent.profile_id)

    async def _guarded(
        self, agent: LLMAgent, mind: MindState, obs: ObservationPacket, knowledge: KnowledgeView, tick: int
    ) -> CycleResult:
        try:
            return await agent.run_cycle(mind, obs, knowledge, tick)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # a bug in runtime code must not stop the town (README_AGENT_RUNTIME §6)
            message = "".join(traceback.format_exception_only(type(exc), exc)).strip()
            frames = traceback.extract_tb(exc.__traceback__)
            if frames:
                last = frames[-1]
                message += f" (at {last.filename.rsplit('/mas/', 1)[-1]}:{last.lineno})"
            return CycleResult(
                agent.agent_id,
                tick,
                agent.profile_id,
                None,
                events=[
                    Emitted(
                        "town.error_logged",
                        ErrorLogged(
                            component="agent_runtime", error_class=type(exc).__name__, message=message[:500]
                        ),
                        actor=TOWN,
                        subject=agent_subject(agent.agent_id),
                    )
                ],
                lost_reason=f"error: {type(exc).__name__}",
            )

    async def settle(self) -> None:
        """Wait for every decision in flight (lockstep clock)."""
        if self._flight:
            await asyncio.wait([f.task for f in self._flight.values()])

    def collect(self, tick: int) -> list[tuple[CycleResult, list[Emitted]]]:
        """Finished cycles in agent order, each with its events (subjective changes applied now)."""
        done = sorted(a for a, f in self._flight.items() if f.task.done())
        out = []
        for aid in done:
            flight = self._flight.pop(aid)
            if flight.task.cancelled():
                continue
            result = flight.task.result()
            events = list(result.events)
            if result.apply is not None:
                events += result.apply()
            if result.unavailable:
                self.state.backoff_until[result.profile_id] = tick + self.cfg.agent_runtime.backoff_ticks
            if result.lost_reason is not None:
                events.append(
                    Emitted(
                        "agent.decision_lost",
                        DecisionLost(reason=result.lost_reason, decision_started_tick=result.started_tick),
                        actor=agent_actor(aid),
                        subject=agent_subject(aid),
                        visibility="private",
                    )
                )
            out.append((result, events))
        return out

    def on_tick(self, tick: int) -> list[Emitted]:
        if tick % self.cfg.memory.forgetting.every_ticks == 0:
            return self.memory.forget(tick)
        return []

    async def aclose(self) -> None:
        for f in self._flight.values():
            f.task.cancel()
        if self._flight:
            await asyncio.gather(*(f.task for f in self._flight.values()), return_exceptions=True)
        self._flight.clear()
        await self.router.aclose()
