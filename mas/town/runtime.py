"""Town Runtime: clock, tick loop, run states, checkpoints and recovery (README_TOWN_RUNTIME).

One tick (§4):
  1. ``world.advance`` — deterministic world processes;
  2. the scheduler picks due agents; each gets an observation and returns a decision;
  3. ``world.resolve`` — proposals applied in a seeded order;
  4. events get envelopes and are committed together with the new snapshot.

Every random draw comes from a stream derived from (seed, town, purpose, tick), so resuming
from the stored snapshot continues exactly as an uninterrupted run would.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from mas import __version__
from mas.agents.mock import MockAgent, MockKnowledge
from mas.agents.scheduler import Scheduler, SchedulerState
from mas.config.loader import ResolvedTown
from mas.contracts.actions import ActionProposal, ActionRequest, ActionType
from mas.contracts.events import EventEnvelope
from mas.contracts.events.catalogue import (
    AgentSpawned,
    CheckpointSaved,
    DecisionProposed,
    ObservationReceived,
    RunControl,
    TickAdvanced,
    TownStarted,
    TownStopped,
)
from mas.contracts.events.envelope import Actor
from mas.contracts.ids import new_id
from mas.rng import make_rng
from mas.storage.store import CheckpointRow, RunRow, StoreError, TownStore
from mas.world.engine import SIM_EPOCH_MS, Emitted, WorldEngine, agent_actor, agent_subject
from mas.world.setup import SetupError, build_initial_state
from mas.world.state import WorldState

RunState = Literal["created", "running", "paused", "stopping", "stopped", "failed"]
OPERATOR = Actor(kind="operator")
TOWN = Actor(kind="town")
URGENT_NEEDS = ("food", "rest")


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
        )


@dataclass
class TickReport:
    tick: int
    events: int
    decisions: int


class TownRuntime:
    def __init__(self, resolved: ResolvedTown, store: TownStore) -> None:
        self.resolved = resolved
        self.cfg = resolved.config
        self.store = store
        self.town_id = self.cfg.town.town_id
        self.run_state: RunState = "created"
        self._pending: list[Emitted] = []
        self._resume = asyncio.Event()
        self._resume.set()
        self._stop = False
        # set by create() / open()
        self.seed = 0
        self.simulation_id = ""
        self.tick = 0
        self.engine: WorldEngine
        self.scheduler: Scheduler
        self.writer: EventWriter
        self.agents: dict[str, MockAgent] = {}

    # ------------------------------------------------------------------ lifecycle
    @classmethod
    def create(
        cls, resolved: ResolvedTown, db_path: Path | str, *, simulation_id: str | None = None
    ) -> TownRuntime:
        store = TownStore(db_path)
        if store.run() is not None:
            store.close()
            raise StoreError(f"{db_path} already holds a run; resume it or use another path")
        rt = cls(resolved, store)
        rt.seed = rt.cfg.simulation.seed
        rt.simulation_id = simulation_id or default_simulation_id(rt.seed, rt.town_id)
        state = build_initial_state(rt.cfg, rt.seed)
        rt._wire(state, SchedulerState())
        rt.writer = EventWriter(
            rt.simulation_id, rt.town_id, rt.seed, rt.cfg.simulation.ticks_per_round, 0, 0
        )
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
    def open(cls, resolved: ResolvedTown, db_path: Path | str) -> TownRuntime:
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
        rt = cls(resolved, store)
        rt.seed = row.seed
        rt.simulation_id = row.simulation_id
        rt.tick = row.tick
        rt._wire(
            WorldState.model_validate(row.snapshot["world"]),
            SchedulerState.model_validate(row.snapshot["scheduler"]),
        )
        rt.writer = EventWriter(
            rt.simulation_id,
            rt.town_id,
            rt.seed,
            rt.cfg.simulation.ticks_per_round,
            row.town_sequence,
            row.lamport,
        )
        cps = store.checkpoints()
        rt._pending.append(
            Emitted(
                "town.started",
                TownStarted(runtime_version=__version__, resumed_from=cps[-1].checkpoint_id if cps else None),
                actor=TOWN,
            )
        )
        rt._commit()
        return rt

    def _wire(self, state: WorldState, sched: SchedulerState) -> None:
        if self.cfg.population.agent_kind != "mock":
            raise SetupError(f"agent_kind {self.cfg.population.agent_kind!r}: only mock agents run before M3")
        self.engine = WorldEngine(self.cfg, state, self.seed)
        self.scheduler = Scheduler(self.cfg.scheduler, self.cfg.agent_runtime, self.seed, self.town_id, sched)
        self.agents = {
            aid: MockAgent(self._knowledge(aid), a.traits) for aid, a in sorted(state.agents.items())
        }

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

    def close(self) -> None:
        self.store.close()

    # ------------------------------------------------------------------ one tick
    def snapshot(self) -> dict[str, Any]:
        return {
            "world": self.engine.state.model_dump(mode="json"),
            "scheduler": self.scheduler.state.model_dump(mode="json"),
        }

    def _commit(self, *, checkpoint: bool = False) -> None:
        tick = self.tick
        cp: CheckpointRow | None = None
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
        )
        self._pending = []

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

    def step(self) -> TickReport:
        t = self.tick + 1
        self.tick = t
        engine = self.engine
        out = self._pending
        out += engine.advance(t)
        available, urgent = self._flags()
        proposals: list[ActionProposal] = []
        for aid in self.scheduler.due(t, available, urgent):
            agent_state = engine.state.agents[aid]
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
            out.append(
                Emitted(
                    "agent.decision_proposed",
                    DecisionProposed(
                        proposal=proposal,
                        model_profile_id=agent_state.identity.model_profile_id,
                        prompt_template_version=mock.prompt_template_version,
                        latency_ms=0,
                    ),
                    actor=agent_actor(aid),
                    subject=agent_subject(aid),
                    visibility="private",
                )
            )
            self.scheduler.decided(aid, t, agent_state.traits)
            proposals.append(proposal)
        out += engine.resolve(proposals, t)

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

    async def run(self, max_ticks: int | None = None, tick_ms: int | None = None) -> int:
        """Run until ``max_ticks`` (absolute) or a stop request; returns the last tick."""
        limit = max_ticks if max_ticks is not None else self.cfg.simulation.max_ticks
        pace_ms = self.cfg.clock.tick_ms if tick_ms is None else tick_ms
        self.run_state = "running"
        while not self._stop and (limit is None or self.tick < limit):
            await self._resume.wait()
            if self._stop:
                break
            started = time.monotonic()
            self.step()
            wait = pace_ms / 1000 - (time.monotonic() - started)
            await asyncio.sleep(max(0.0, wait))
        self.stop("max_ticks reached" if not self._stop else "stop requested")
        return self.tick
