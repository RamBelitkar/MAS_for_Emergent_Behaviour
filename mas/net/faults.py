"""Fault injection between the net node and the socket (README_PEER_TO_PEER_NETWORK §7).

For tests and for "unreliable roads" as an experimental condition. Decisions come from a seeded
generator, so a run's fault pattern depends only on (seed, town, link, frame number).
"""

from __future__ import annotations

from dataclasses import dataclass

from mas.contracts.config.sections import FaultInjection
from mas.rng import make_rng


@dataclass(frozen=True)
class Plan:
    """What happens to one outgoing frame: how many copies are sent and after which delays (s)."""

    delays: tuple[float, ...]  # empty = dropped


class FaultLayer:
    def __init__(self, cfg: FaultInjection, seed: int, town_id: str) -> None:
        self.cfg = cfg
        self.seed = seed
        self.town_id = town_id
        self._n: dict[str, int] = {}

    @property
    def active(self) -> bool:
        return self.cfg.enabled

    def cut(self, peer: str, tick: int) -> bool:
        """True while a scheduled partition separates this town from ``peer``."""
        if not self.cfg.enabled:
            return False
        for p in self.cfg.partitions:
            if p.from_tick <= tick <= p.to_tick and (self.town_id in p.towns) != (peer in p.towns):
                return True
        return False

    def plan(self, peer: str, tick: int, reliable: bool) -> Plan:
        """Fate of one frame to ``peer``. Control frames (hello, heartbeat) are only cut by partitions."""
        if self.cut(peer, tick):
            return Plan(())
        if not self.cfg.enabled or not reliable:
            return Plan((0.0,))
        n = self._n[peer] = self._n.get(peer, 0) + 1
        rng = make_rng(self.seed, self.town_id, "faults", peer, n)
        if rng.random() < self.cfg.drop:
            return Plan(())
        lo, hi = self.cfg.delay_ms
        copies = 2 if rng.random() < self.cfg.duplicate else 1
        delays = []
        for _ in range(copies):
            d = (lo + rng.random() * (hi - lo)) / 1000 if hi > lo else lo / 1000
            if rng.random() < self.cfg.reorder:
                d += 0.05 + rng.random() * 0.2  # held back so later frames overtake it
            delays.append(d)
        return Plan(tuple(delays))
