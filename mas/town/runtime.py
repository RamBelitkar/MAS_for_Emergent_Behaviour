"""Town Runtime: clock, tick loop, run states, checkpoints and recovery (README_TOWN_RUNTIME).

One tick (§4):
  1. ``world.advance`` — deterministic world processes;
  2. the scheduler picks due agents; each gets an observation. Mock agents decide at once;
     LLM agents start an async decision cycle (README_AGENT_RUNTIME §4);
  3. finished LLM cycles are collected (``clock.mode: lockstep`` waits for all of them,
     ``free_running`` takes those that are done) and become proposals;
  4. ``world.resolve`` — proposals applied in a seeded order;
  5. events get envelopes and are committed together with the new snapshot and changed memories.

Every random draw comes from a stream derived from (seed, town, purpose, tick), so resuming
from the stored snapshot continues exactly as an uninterrupted run would (for mock agents;
model output is not reproducible, README_REPRODUCIBILITY).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from mas import __version__
from mas.agents.mock import MockAgent, MockKnowledge
from mas.agents.runtime import AgentRuntime, AgentRuntimeState
from mas.agents.scheduler import Scheduler, SchedulerState
from mas.config.loader import ResolvedTown
from mas.contracts.actions import ActionProposal, ActionRequest, ActionType
from mas.contracts.agent import (
    KnowledgeView,
    NodeKnowledge,
    ObservationPacket,
    PlaceView,
    RecipeKnowledge,
    StructureKnowledge,
)
from mas.contracts.events import EventEnvelope
from mas.contracts.events.catalogue import (
    AgentSpawned,
    CheckpointSaved,
    DecisionDeferred,
    DecisionLost,
    DecisionProposed,
    EnvelopeDelivered,
    ObservationReceived,
    PeerEvent,
    RoundLagging,
    RunControl,
    RunStarted,
    TickAdvanced,
    TownStarted,
    TownStopped,
)
from mas.contracts.events.emitted import Emitted, agent_actor, agent_subject
from mas.contracts.events.envelope import Actor, ExperimentRef
from mas.contracts.ids import SIM_EPOCH_MS, new_id
from mas.contracts.net import CrossTownIn, MigrationBody
from mas.models.router import AdapterFactory, ModelRouter
from mas.rng import make_rng
from mas.storage.store import CheckpointRow, OutboxRow, ProcessedRow, RunRow, StoreError, TownStore
from mas.world.actions import STRUCTURES
from mas.world.engine import WorldEngine
from mas.world.setup import SetupError, build_initial_state
from mas.world.state import WorldState

if TYPE_CHECKING:
    from mas.net.node import NetNode
    from mas.town.mitigation import MitigationHandler

RunState = Literal["created", "running", "paused", "stopping", "stopped", "failed"]
OPERATOR = Actor(kind="operator")
TOWN = Actor(kind="town")
NET = Actor(kind="network")
URGENT_NEEDS = ("food", "rest")
PROVIDERS_WITH_ADAPTER = {"ollama", "openai_compat", "mock"}


def snapshot_hash(snapshot: dict[str, Any]) -> str:
    text = json.dumps(snapshot, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def default_simulation_id(seed: int, town_id: str) -> str:
    return new_id("run", make_rng(seed, town_id, "simulation-id"), SIM_EPOCH_MS)


class EventWriter:
    """Turns :class:`Emitted` records into envelopes with sequence, Lamport time and a deterministic ID."""

    def __init__(
        self, simulation_id: str, town_id: str, seed: int, ticks_per_round: int, seq: int, lamport: int
    ) -> None:
        self.simulation_id = simulation_id
        self.town_id = town_id
        self.seed = seed
        self.ticks_per_round = ticks_per_round
        self.seq = seq
        self.lamport = lamport
        self.experiment: ExperimentRef | None = None  # set by the experiment runner (--experiment)

    def envelope(self, em: Emitted, tick: int) -> EventEnvelope:
        self.seq += 1
        self.lamport += 1
        rng = make_rng(self.seed, self.town_id, "event", self.seq)
        return EventEnvelope(
            event_id=new_id("evt", rng, SIM_EPOCH_MS + tick * 1000),
            schema_version=1,
            simulation_id=self.simulation_id,
            source_town_id=self.town_id,
            town_sequence=self.seq,
            lamport=self.lamport,
            simulation_tick=tick,
            round=tick // self.ticks_per_round,
            occurred_at=datetime.now(UTC),
            event_type=em.event_type,
            actor=em.actor,
            subject=em.subject,
            visibility=em.visibility,
            correlation_id=em.correlation_id,
            payload=em.payload.model_dump(mode="json", by_alias=True),
            experiment=self.experiment,
        )


@dataclass
class TickReport:
    tick: int
    events: int
    decisions: int


class TownRuntime:
    def __init__(
        self,
        resolved: ResolvedTown,
        store: TownStore,
        adapter_factory: AdapterFactory | None = None,
        router: ModelRouter | None = None,
    ) -> None:
        self.resolved = resolved
        self.cfg = resolved.config
        self.store = store
        self.town_id = self.cfg.town.town_id
        self.run_state: RunState = "created"
        self._pending: list[Emitted] = []
        self._resume = asyncio.Event()
        self._resume.set()
        self._stop = False
        self._adapter_factory = adapter_factory
        self._router = router
        self._described = False
        # set by create() / open()
        self.seed = 0
        self.simulation_id = ""
        self.tick = 0
        self.engine: WorldEngine
        self.scheduler: Scheduler
        self.writer: EventWriter
        self.agents: dict[str, MockAgent] = {}
        self.agent_runtime: AgentRuntime | None = None
        # M5/M6: network node, commit listeners (local API stream), watchdog alerts
        self.net: NetNode | None = None
        self._processed: list[CrossTownIn] = []
        self.on_commit: list[Callable[[list[EventEnvelope], int], None]] = []
        self.alerts: list[Emitted] = []
        self.mitigation: MitigationHandler | None = (
            None  # set by the observer link (README_MITIGATION_ENGINE)
        )
        self.last_tick_at = time.monotonic()
        self.waiting: Literal["start_gate", "round_barrier"] | None = None  # shown by the local API
        # M7: observer link adds a state sample every ``sample_every`` ticks (town.state_sampled)
        self.sampler: Callable[[], Emitted] | None = None
        self.sample_every = 0
        self._last_sample = -1

    @property
    def is_llm(self) -> bool:
        return self.agent_runtime is not None

    # ------------------------------------------------------------------ lifecycle
    @classmethod
    def create(
        cls,
        resolved: ResolvedTown,
        db_path: Path | str,
        *,
        simulation_id: str | None = None,
        adapter_factory: AdapterFactory | None = None,
        router: ModelRouter | None = None,
        experiment: ExperimentRef | None = None,
        run_started: RunStarted | None = None,
    ) -> TownRuntime:
        store = TownStore(db_path)
        if store.run() is not None:
            store.close()
            raise StoreError(f"{db_path} already holds a run; resume it or use another path")
        rt = cls(resolved, store, adapter_factory, router)
        rt.seed = rt.cfg.simulation.seed
        rt.simulation_id = simulation_id or default_simulation_id(rt.seed, rt.town_id)
        state = build_initial_state(rt.cfg, rt.seed)
        try:
            rt._wire(state, SchedulerState(), None)
        except SetupError:
            store.close()
            raise
        rt.writer = EventWriter(
            rt.simulation_id, rt.town_id, rt.seed, rt.cfg.simulation.ticks_per_round, 0, 0
        )
        rt.writer.experiment = experiment
        if run_started is not None:  # the experiment runner's manifest, first event of the run
            rt._pending.append(Emitted("run.started", run_started, actor=OPERATOR))
        for aid in sorted(state.agents):
            a = state.agents[aid]
            traits_json = json.dumps(a.traits.model_dump(mode="json"), sort_keys=True)
            rt._pending.append(
                Emitted(
                    "agent.spawned",
                    AgentSpawned(
                        identity=a.identity,
                        traits_hash="sha256:" + hashlib.sha256(traits_json.encode()).hexdigest(),
                    ),
                    subject=agent_subject(aid),
                )
            )
            rt.scheduler.register(aid, 0)
        rt._pending.append(Emitted("town.started", TownStarted(runtime_version=__version__), actor=TOWN))
        rt._commit(checkpoint=True)
        return rt

    @classmethod
    def open(
        cls,
        resolved: ResolvedTown,
        db_path: Path | str,
        *,
        adapter_factory: AdapterFactory | None = None,
        router: ModelRouter | None = None,
    ) -> TownRuntime:
        """Resume the run stored at ``db_path`` from its last committed tick (§5)."""
        store = TownStore(db_path)
        row = store.run()
        if row is None:
            store.close()
            raise StoreError(f"{db_path} holds no run to resume")
        if row.config_hash != resolved.hash:
            store.close()
            raise StoreError(f"config changed since the run started ({row.config_hash} != {resolved.hash})")
        last = store.last_sequence()
        if last != row.town_sequence:
            store.close()
            raise StoreError(f"event log ends at {last} but the snapshot expects {row.town_sequence}")
        if snapshot_hash(row.snapshot) != row.state_hash:
            store.close()
            raise StoreError("stored snapshot does not match its hash")
        rt = cls(resolved, store, adapter_factory, router)
        rt.seed = row.seed
        rt.simulation_id = row.simulation_id
        rt.tick = row.tick
        rt._wire(
            WorldState.model_validate(row.snapshot["world"]),
            SchedulerState.model_validate(row.snapshot["scheduler"]),
            row.snapshot.get("agents"),
        )
        rt.writer = EventWriter(
            rt.simulation_id,
            rt.town_id,
            rt.seed,
            rt.cfg.simulation.ticks_per_round,
            row.town_sequence,
            row.lamport,
        )
        first = store.page(0, limit=1)
        rt.writer.experiment = first[0].experiment if first else None
        cps = store.checkpoints()
        rt._pending.append(
            Emitted(
                "town.started",
                TownStarted(runtime_version=__version__, resumed_from=cps[-1].checkpoint_id if cps else None),
                actor=TOWN,
            )
        )
        if rt.agent_runtime is not None:
            rt.agent_runtime.load_memories(store.memories(), store.vectors())
            rt._pending += rt.agent_runtime.recover()
        rt._commit()
        return rt

    def _wire(self, state: WorldState, sched: SchedulerState, agents_snapshot: dict[str, Any] | None) -> None:
        kind = self.cfg.population.agent_kind
        if kind not in ("mock", "llm"):
            raise SetupError(f"agent_kind {kind!r} is not supported by the town runtime")
        self.engine = WorldEngine(self.cfg, state, self.seed)
        self.engine.simulation_id = self.simulation_id
        self.scheduler = Scheduler(self.cfg.scheduler, self.cfg.agent_runtime, self.seed, self.town_id, sched)
        if kind == "mock":
            self.agents = {
                aid: MockAgent(self._knowledge(aid), a.traits) for aid, a in sorted(state.agents.items())
            }
            return
        pop = self.cfg.population
        if pop.values is not None or pop.ambition is not None:
            raise SetupError(
                "population.values / population.ambition pools are not implemented yet; remove them"
            )
        for aid, a in sorted(state.agents.items()):
            pid = a.identity.model_profile_id
            profile = self.cfg.model_profiles.get(pid)
            if profile is None:
                raise SetupError(f"{aid}: model profile {pid!r} is not loaded")
            if profile.provider not in PROVIDERS_WITH_ADAPTER:
                raise SetupError(f"{aid}: provider {profile.provider!r} has no adapter yet")
        self.agent_runtime = AgentRuntime(
            self.cfg,
            self.seed,
            self.town_id,
            {aid: (a.identity.model_profile_id, a.traits) for aid, a in sorted(state.agents.items())},
            AgentRuntimeState.model_validate(agents_snapshot) if agents_snapshot else None,
            router=self._router,
            adapter_factory=self._adapter_factory,
        )

    def _knowledge(self, aid: str) -> MockKnowledge:
        st = self.engine.state
        a = st.agents[aid]
        homes = [loc.id for loc in self.cfg.world_template.locations if loc.kind == "residential"]
        return MockKnowledge(
            agent_id=aid,
            role=a.identity.role_ids[0],
            home=homes[0] if homes else a.location,
            nodes={n: (st.nodes[n].location, st.nodes[n].resource) for n in a.known_nodes if n in st.nodes},
            recipes={r: self.engine.recipes[r] for r in a.known_recipes if r in self.engine.recipes},
            location_kinds={loc.id: loc.kind for loc in self.cfg.world_template.locations},
            markets=tuple(self.engine.markets),
            edible=frozenset(r.id for r in self.cfg.resources if r.edible),
        )

    def knowledge_view(self, aid: str) -> KnowledgeView:
        """What an LLM agent knows: the public map plus its own starting and learned knowledge."""
        st = self.engine.state
        a = st.agents[aid]
        wt = self.cfg.world_template
        routes: dict[str, dict[str, int]] = {loc.id: {} for loc in wt.locations}
        for x, y, ticks in wt.edges:
            routes[x][y] = ticks
            routes[y][x] = ticks
        homes = [loc.id for loc in wt.locations if loc.kind == "residential"]
        return KnowledgeView(
            display_name=a.identity.display_name,
            town_name=self.cfg.town.display_name,
            role=a.identity.role_ids[0],
            home=homes[0] if homes else None,
            places=[
                PlaceView(location_id=loc.id, kind=loc.kind, routes=dict(sorted(routes[loc.id].items())))
                for loc in wt.locations
            ],
            known_nodes=[
                NodeKnowledge(node_id=n, location=st.nodes[n].location, resource=st.nodes[n].resource)
                for n in sorted(a.known_nodes)
                if n in st.nodes
            ],
            known_recipes=[
                RecipeKnowledge(
                    recipe_id=r.id,
                    inputs=dict(r.inputs),
                    outputs=dict(r.outputs),
                    ticks=r.ticks,
                    needs_structure=r.requires.structure,
                )
                for rid in sorted(a.known_recipes)
                if (r := self.engine.recipes.get(rid)) is not None
            ],
            structures=[
                StructureKnowledge(
                    structure_type=name,
                    cost=dict(spec["cost"]),
                    ticks=spec["ticks"],
                    needs_tools=spec["needs_tools"],
                )
                for name, spec in sorted(STRUCTURES.items())
            ],
            edible=sorted(r.id for r in self.cfg.resources if r.edible),
            ticks_per_day=self.cfg.simulation.ticks_per_day,
        )

    def close(self) -> None:
        self.store.close()

    # ------------------------------------------------------------------ one tick
    def snapshot(self) -> dict[str, Any]:
        snap: dict[str, Any] = {
            "world": self.engine.state.model_dump(mode="json"),
            "scheduler": self.scheduler.state.model_dump(mode="json"),
        }
        if self.agent_runtime is not None:
            snap["agents"] = self.agent_runtime.snapshot()
        return snap

    # ------------------------------------------------------------------ other towns (M6)
    def attach_net(self, node: NetNode) -> None:
        if self.cfg.distributed.time_mode == "lockstep_global":
            raise SetupError("distributed.time_mode lockstep_global needs the run controller (M8)")
        self.net = node

    def _network_in(self, t: int) -> list[Emitted]:
        """Link changes, network events and inbound envelopes due at this tick (README_TOWN_RUNTIME §4)."""
        assert self.net is not None
        out: list[Emitted] = []
        for town, up in self.net.take_link_changes():
            out.append(
                Emitted(
                    "network.peer_connected" if up else "network.peer_disconnected",
                    PeerEvent(peer_town_id=town),
                    actor=NET,
                )
            )
            self.engine.set_link(town, up, t)
        out += self.net.take_events()
        for item in self.net.due(t):
            out.append(
                Emitted(
                    "network.envelope_delivered",
                    EnvelopeDelivered(
                        envelope_id=item.envelope_id,
                        from_town=item.from_town,
                        kind=item.kind,
                        idempotency_key=item.idempotency_key,
                        sender_tick=item.sender_tick,
                        body=item.body,
                    ),
                    actor=NET,
                    visibility="observer",
                )
            )
            out += self.engine.receive(item, t)
            self._processed.append(item)
        return out

    def _arrive(self, bundle: Any, tick: int) -> None:
        aid = bundle.identity.agent_id
        self.scheduler.register(aid, tick)
        if self.agent_runtime is None:
            self.agents[aid] = MockAgent(self._knowledge(aid), bundle.traits)
        else:
            profile = self.engine.state.agents[aid].identity.model_profile_id
            self.agent_runtime.import_agent(bundle, profile, tick)

    def _cross_town_commit(self, tick: int) -> tuple[list[OutboxRow], list[ProcessedRow], list[CrossTownIn]]:
        """Arrivals join the scheduler; requests become signed outbox rows in this tick's transaction."""
        engine = self.engine
        for bundle in engine.take_arrivals():
            self._arrive(bundle, tick)
        outs = engine.take_outbound()
        for i, o in enumerate(outs):
            if o.kind != "migration" or o.body.get("step") != "commit":
                continue
            body = MigrationBody.model_validate(o.body)
            self.agents.pop(body.agent_id, None)
            if self.agent_runtime is not None and body.bundle is not None:
                bundle = self.agent_runtime.export_agent(body.agent_id, body.bundle)
                outs[i] = o.model_copy(
                    update={"body": body.model_copy(update={"bundle": bundle}).model_dump(mode="json")}
                )
        items, self._processed = self._processed, []
        if self.net is None:
            return [], [], items
        return self.net.prepare(outs, tick, self.writer.lamport), self.net.processed_rows(items, tick), items

    def behind_peers(self) -> bool:
        """True when a connected peer is more than one round ahead (``distributed.catch_up``)."""
        if self.net is None or not self.cfg.distributed.catch_up:
            return False
        ahead = [t for t in self.net.peer_ticks().values() if t is not None]
        return bool(ahead) and max(ahead) > self.tick + self.cfg.simulation.ticks_per_round

    async def _start_gate(self, timeout: float) -> None:
        """New run: wait until every peer is connected so the towns start together (lab start)."""
        assert self.net is not None
        started = time.monotonic()
        self.waiting = "start_gate"
        try:
            await self._start_gate_loop(started, timeout)
        finally:
            self.waiting = None

    async def _start_gate_loop(self, started: float, timeout: float) -> None:
        assert self.net is not None
        while not self._stop:
            missing = sorted(t for t, link in self.net.status().items() if link.state != "connected")
            if not missing:
                return
            waited = time.monotonic() - started
            if waited > timeout:
                self.alerts.append(
                    Emitted(
                        "sync.round_lagging",
                        RoundLagging(round=0, waited_s=round(waited, 3), lagging_towns=missing),
                        actor=TOWN,
                        visibility="observer",
                    )
                )
                return
            await asyncio.sleep(0.2)

    async def _round_barrier(self) -> None:
        """``round_sync``: wait until connected neighbours reached this round end, or time out (§3)."""
        assert self.net is not None
        self.net.announce()
        started = time.monotonic()
        timeout = self.cfg.distributed.round_timeout_s
        self.waiting = "round_barrier"
        try:
            await self._barrier_loop(started, timeout)
        finally:
            self.waiting = None

    async def _barrier_loop(self, started: float, timeout: float) -> None:
        assert self.net is not None
        while not self._stop:
            behind = sorted(t for t, rt in self.net.peer_ticks().items() if rt is None or rt < self.tick)
            if not behind:
                return
            waited = time.monotonic() - started
            if waited > timeout:
                self.alerts.append(
                    Emitted(
                        "sync.round_lagging",
                        RoundLagging(
                            round=self.tick // self.cfg.simulation.ticks_per_round,
                            waited_s=round(waited, 3),
                            lagging_towns=behind,
                        ),
                        actor=TOWN,
                        visibility="observer",
                    )
                )
                return
            await asyncio.sleep(0.05)

    def _commit(self, *, checkpoint: bool = False) -> None:
        tick = self.tick
        cp: CheckpointRow | None = None
        if self.alerts:
            self._pending += self.alerts
            self.alerts = []
        outbox, processed, delivered = self._cross_town_commit(tick)
        if (
            self.sampler is not None
            and self.sample_every > 0
            and tick % self.sample_every == 0
            and tick != self._last_sample
        ):
            self._last_sample = tick
            self._pending.append(self.sampler())
        snap = self.snapshot()
        state_hash = snapshot_hash(snap)
        if checkpoint:
            cp_id = new_id(
                "ckpt", make_rng(self.seed, self.town_id, "checkpoint", tick), SIM_EPOCH_MS + tick * 1000
            )
            self._pending.append(
                Emitted(
                    "town.checkpoint_saved",
                    CheckpointSaved(
                        checkpoint_id=cp_id,
                        tick=tick,
                        town_sequence=self.writer.seq + len(self._pending) + 1,
                        state_hash=state_hash,
                    ),
                    actor=TOWN,
                )
            )
        envelopes = [self.writer.envelope(em, tick) for em in self._pending]
        if checkpoint:
            cp = CheckpointRow(cp_id, tick, self.writer.seq, state_hash, snap)
        memories, vectors = (
            self.agent_runtime.take_dirty_memories() if self.agent_runtime is not None else ([], [])
        )
        self.store.commit(
            envelopes,
            RunRow(
                simulation_id=self.simulation_id,
                town_id=self.town_id,
                seed=self.seed,
                config_hash=self.resolved.hash,
                run_state=self.run_state,
                tick=tick,
                town_sequence=self.writer.seq,
                lamport=self.writer.lamport,
                snapshot=snap,
                state_hash=state_hash,
            ),
            cp,
            memories,
            vectors,
            outbox,
            processed,
        )
        self._pending = []
        if self.net is not None:
            self.net.committed()
            self.net.acknowledge(delivered)
        for listener in self.on_commit:
            listener(envelopes, tick)

    def _flags(self) -> tuple[list[str], list[str]]:
        threshold = self.cfg.scheduler.urgent_need_threshold
        available, urgent = [], []
        for aid, a in sorted(self.engine.state.agents.items()):
            if a.identity.status != "active" or a.activity is not None:
                continue
            available.append(aid)
            if any(a.needs.get(n, 0.0) >= threshold for n in URGENT_NEEDS):
                urgent.append(aid)
        return available, urgent

    def _deferred(self, aid: str, deferrals: int) -> Emitted:
        return Emitted(
            "agent.decision_deferred",
            DecisionDeferred(
                deferrals=deferrals, model_profile_id=self.engine.state.agents[aid].identity.model_profile_id
            ),
            actor=agent_actor(aid),
            subject=agent_subject(aid),
            visibility="observer",
        )

    def _observe(self, aid: str, t: int, out: list[Emitted]) -> ObservationPacket:
        engine = self.engine
        obs = engine.observe(aid)
        out += engine.consume_observation(aid, obs)
        obs_json = obs.model_dump_json(by_alias=True)
        out.append(
            Emitted(
                "agent.observation_received",
                ObservationReceived(
                    observation_hash="sha256:" + hashlib.sha256(obs_json.encode()).hexdigest(),
                    counts={
                        "nearby_agents": len(obs.nearby_agents),
                        "inbox": len(obs.inbox),
                        "outcomes": len(obs.outcomes),
                        "open_trades": len(obs.open_trades),
                    },
                    packet=obs if self.cfg.events.log_observations == "full" else None,
                ),
                actor=agent_actor(aid),
                subject=agent_subject(aid),
                visibility="private",
            )
        )
        return obs

    def _proposed(self, proposal: ActionProposal, version: str, latency_ms: int) -> Emitted:
        aid = proposal.agent_id
        return Emitted(
            "agent.decision_proposed",
            DecisionProposed(
                proposal=proposal,
                model_profile_id=self.engine.state.agents[aid].identity.model_profile_id,
                prompt_template_version=version,
                latency_ms=latency_ms,
            ),
            actor=agent_actor(aid),
            subject=agent_subject(aid),
            visibility="private",
        )

    def _begin(self) -> tuple[int, list[Emitted], list[ActionProposal]]:
        """Steps 1-2: world processes, then observations and decision starts for due agents."""
        t = self.tick + 1
        self.tick = t
        engine = self.engine
        ar = self.agent_runtime
        out = self._pending
        out += engine.advance(t)
        if self.net is not None:
            out += self._network_in(t)
        if self.mitigation is not None and self.mitigation.queue:
            out += self.mitigation.apply_due()
        if ar is not None:
            out += ar.on_tick(t)
        available, urgent = self._flags()
        limit = None
        if ar is not None:
            available = [a for a in available if not ar.blocked(a, t)]
            limit = self.cfg.scheduler.max_concurrent_decisions - len(ar.in_flight())
        due, deferred = self.scheduler.due(t, available, urgent, limit)
        out += [self._deferred(a, self.scheduler.state.deferrals[a]) for a in deferred]
        proposals: list[ActionProposal] = []
        for aid in due:
            agent_state = engine.state.agents[aid]
            if ar is not None:
                if not ar.has_capacity(aid):
                    out.append(self._deferred(aid, self.scheduler.defer(aid)))
                    continue
                obs = self._observe(aid, t, out)
                ar.start(aid, obs, self.knowledge_view(aid), t)
                self.scheduler.decided(aid, t, agent_state.traits)
                continue
            obs = self._observe(aid, t, out)
            mock = self.agents[aid]
            mock.k = self._knowledge(aid)
            response = mock.decide(obs, make_rng(self.seed, self.town_id, aid, "decide", t))
            req = response.decision.action or ActionRequest(
                action_type=ActionType.WAIT, intent_summary=response.decision.intent_summary
            )
            proposal = ActionProposal(
                proposal_id=new_id(
                    "prop", make_rng(self.seed, self.town_id, aid, "proposal", t), SIM_EPOCH_MS + t * 1000
                ),
                agent_id=aid,
                action_type=req.action_type,
                parameters=req.parameters,
                intent_summary=req.intent_summary,
                decision_started_tick=t,
                submitted_tick=t,
            )
            out.append(self._proposed(proposal, mock.prompt_template_version, 0))
            self.scheduler.decided(aid, t, agent_state.traits)
            proposals.append(proposal)
        return t, out, proposals

    def _finish(self, t: int, out: list[Emitted], proposals: list[ActionProposal]) -> TickReport:
        """Steps 3-5: collect finished LLM cycles, resolve, wake agents, commit."""
        if self.agent_runtime is not None:
            for result, events in self.agent_runtime.collect(t):
                out += events
                if result.proposal is not None:
                    proposal = result.proposal.model_copy(update={"submitted_tick": t})
                    out.append(self._proposed(proposal, result.prompt_version, result.latency_ms))
                    proposals.append(proposal)
        out += self.engine.resolve(proposals, t)
        self.engine.publish_news(out)

        wake_types = self.scheduler.wake_on()
        self.scheduler.wake(
            sorted(
                {
                    em.subject.id
                    for em in out
                    if em.event_type in wake_types and em.subject and em.subject.kind == "agent"
                }
            ),
            t,
        )
        if t % self.cfg.events.tick_event_every == 0:
            out.append(
                Emitted(
                    "town.tick_advanced",
                    TickAdvanced(tick=t, round=t // self.cfg.simulation.ticks_per_round),
                    actor=TOWN,
                )
            )
        n_events = len(out)
        self._pending = out
        self._commit(checkpoint=t % self.cfg.simulation.checkpoint_every_ticks == 0)
        return TickReport(t, n_events, len(proposals))

    def step(self) -> TickReport:
        """One tick, synchronously. Mock agents only; LLM agents need :meth:`astep`."""
        if self.agent_runtime is not None:
            raise RuntimeError("LLM agents decide asynchronously: use astep() or run()")
        return self._finish(*self._begin())

    async def astep(self) -> TickReport:
        """One tick. With LLM agents and ``clock.mode: lockstep`` it waits for every decision started."""
        t, out, proposals = self._begin()
        if self.agent_runtime is not None:
            if self.cfg.clock.mode == "lockstep":
                await self.agent_runtime.settle()
            else:
                await asyncio.sleep(0)
        return self._finish(t, out, proposals)

    # ------------------------------------------------------------------ control (§3)
    def pause(self, reason: str | None = None) -> None:
        if self.run_state != "running":
            return
        self.run_state = "paused"
        self._resume.clear()
        self._pending.append(Emitted("run.paused", RunControl(reason=reason), actor=OPERATOR))
        self._commit()

    def resume(self, reason: str | None = None) -> None:
        if self.run_state != "paused":
            return
        self.run_state = "running"
        self._pending.append(Emitted("run.resumed", RunControl(reason=reason), actor=OPERATOR))
        self._commit()
        self._resume.set()

    def request_stop(self) -> None:
        self._stop = True
        self._resume.set()

    def stop(self, reason: str | None = None) -> None:
        if self.agent_runtime is not None and self.agent_runtime.in_flight():
            raise RuntimeError("decisions still in flight: use astop()")
        self.run_state = "stopping"
        cps = self.store.checkpoints()
        self._commit(checkpoint=not cps or cps[-1].tick != self.tick)
        cps = self.store.checkpoints()
        last = cps[-1].checkpoint_id if cps else None
        self.run_state = "stopped"
        self._pending.append(
            Emitted("town.stopped", TownStopped(checkpoint_id=last, reason=reason), actor=TOWN)
        )
        self._commit()

    async def astop(self, reason: str | None = None) -> None:
        """Stop; decisions still in flight are cancelled and logged as lost."""
        ar = self.agent_runtime
        if ar is not None:
            for aid, started in ar.in_flight_ticks().items():
                self._pending.append(
                    Emitted(
                        "agent.decision_lost",
                        DecisionLost(
                            reason="town stopped while the decision was in flight",
                            decision_started_tick=started,
                        ),
                        actor=agent_actor(aid),
                        subject=agent_subject(aid),
                        visibility="private",
                    )
                )
            await ar.aclose()
        self.stop(reason)

    async def run(self, max_ticks: int | None = None, tick_ms: int | None = None) -> int:
        """Run until ``max_ticks`` (absolute) or a stop request; returns the last tick."""
        limit = max_ticks if max_ticks is not None else self.cfg.simulation.max_ticks
        pace_ms = self.cfg.clock.tick_ms if tick_ms is None else tick_ms
        self.run_state = "running"
        if self.agent_runtime is not None and not self._described:
            self._pending += await self.agent_runtime.describe()
            self._described = True
        if self.net is not None and self.tick == 0 and self.cfg.distributed.start_gate_s > 0:
            await self._start_gate(self.cfg.distributed.start_gate_s)
        while not self._stop and (limit is None or self.tick < limit):
            await self._resume.wait()
            if self._stop:
                break
            if (
                self.net is not None
                and self.cfg.distributed.time_mode == "round_sync"
                and self.tick > 0
                and self.tick % self.cfg.simulation.ticks_per_round == 0
            ):
                await self._round_barrier()
                if self._stop:
                    break
            started = time.monotonic()
            await self.astep()
            self.last_tick_at = time.monotonic()
            wait = pace_ms / 1000 - (time.monotonic() - started)
            if wait > 0 and self.behind_peers():
                wait = 0.0  # catching up after a restart or a long disconnection
            await asyncio.sleep(max(0.0, wait))
        await self.astop("max_ticks reached" if not self._stop else "stop requested")
        return self.tick
