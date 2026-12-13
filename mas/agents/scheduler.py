"""Decision scheduling: timer, event and urgency triggers (README_AGENT_RUNTIME §3).

The scheduler state is part of the town snapshot so a resumed run schedules exactly as an
uninterrupted one. All jitter comes from per-(agent, tick) seeded streams.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from pydantic import Field

from mas.contracts.agent import Traits
from mas.contracts.base import Contract
from mas.contracts.config.sections import AgentRuntimeSection, SchedulerSection
from mas.rng import make_rng


class SchedulerState(Contract):
    next_tick: dict[str, int] = Field(default_factory=dict)
    last_tick: dict[str, int] = Field(default_factory=dict)
    deferrals: dict[str, int] = Field(default_factory=dict)


class Scheduler:
    def __init__(
        self,
        cfg: SchedulerSection,
        runtime: AgentRuntimeSection,
        seed: int,
        town_id: str,
        state: SchedulerState | None = None,
    ) -> None:
        self.cfg = cfg
        self.runtime = runtime
        self.seed = seed
        self.town_id = town_id
        self.state = state or SchedulerState()

    def register(self, agent_id: str, tick: int) -> None:
        """New agent: first decision within the first interval, spread so agents do not all start together."""
        if agent_id in self.state.next_tick:
            return
        rng = make_rng(self.seed, self.town_id, agent_id, "scheduler-start")
        self.state.next_tick[agent_id] = tick + 1 + int(rng.integers(self.cfg.default_decision_interval))

    def due(
        self, tick: int, available: Iterable[str], urgent: Iterable[str], limit: int | None = None
    ) -> tuple[list[str], list[str]]:
        """Agents that decide this tick, urgent first then in a seeded order, and those deferred.

        ``limit`` caps the number chosen (default ``max_concurrent_decisions``); the runtime
        passes the free capacity when decisions are still in flight. Deferred agents gain
        priority next time (README_AGENT_RUNTIME §5).
        """
        avail = set(available)
        urgent_set = {
            a
            for a in urgent
            if a in avail and tick - self.state.last_tick.get(a, -(10**9)) >= self.runtime.min_decision_gap
        }
        timer = {a for a in avail if self.state.next_tick.get(a, tick) <= tick}
        chosen = sorted(urgent_set | timer)
        order = make_rng(self.seed, self.town_id, "scheduler-order", tick).permutation(len(chosen)).tolist()
        ranked = [chosen[i] for i in order]
        ranked.sort(key=lambda a: (a not in urgent_set, -self.state.deferrals.get(a, 0)))
        cap = (
            self.cfg.max_concurrent_decisions
            if limit is None
            else max(0, min(limit, self.cfg.max_concurrent_decisions))
        )
        for a in ranked[cap:]:
            self.defer(a)
        return ranked[:cap], ranked[cap:]

    def defer(self, agent_id: str) -> int:
        self.state.deferrals[agent_id] = self.state.deferrals.get(agent_id, 0) + 1
        return self.state.deferrals[agent_id]

    def decided(self, agent_id: str, tick: int, traits: Traits) -> None:
        rng = make_rng(self.seed, self.town_id, agent_id, "scheduler", tick)
        c = traits.conscientiousness if traits.conscientiousness is not None else 0.5
        interval = max(1.0, self.cfg.default_decision_interval * (1.25 - 0.5 * c))
        jitter = int(rng.integers(-self.cfg.jitter, self.cfg.jitter + 1)) if self.cfg.jitter else 0
        self.state.next_tick[agent_id] = tick + max(1, round(interval) + jitter)
        self.state.last_tick[agent_id] = tick
        self.state.deferrals.pop(agent_id, None)

    def wake(self, agent_ids: Iterable[str], tick: int) -> None:
        """Event trigger: decide at the next allowed tick."""
        for a in agent_ids:
            if a not in self.state.next_tick:
                continue
            earliest = max(tick + 1, self.state.last_tick.get(a, -(10**9)) + self.runtime.min_decision_gap)
            self.state.next_tick[a] = min(self.state.next_tick[a], earliest)

    def wake_on(self) -> set[str]:
        return set(self.runtime.wake_on)

    def snapshot(self) -> Mapping[str, object]:
        return self.state.model_dump()
