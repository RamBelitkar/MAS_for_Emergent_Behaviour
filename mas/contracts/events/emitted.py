"""An event before it gets an envelope (sequence number, Lamport time, ID).

The World Engine and the Agent Runtime both produce ``Emitted`` records; the town runtime is the
only place that turns them into :class:`EventEnvelope` objects and writes them. Keeping the type
in ``mas.contracts`` lets ``mas.world`` and ``mas.agents`` emit events without importing each other.
"""

from __future__ import annotations

from dataclasses import dataclass

from mas.contracts.events.catalogue import Payload
from mas.contracts.events.envelope import Actor, Subject, Visibility

WORLD = Actor(kind="world")


@dataclass(frozen=True)
class Emitted:
    event_type: str
    payload: Payload
    actor: Actor = WORLD
    subject: Subject | None = None
    visibility: Visibility = "town"
    correlation_id: str | None = None


def agent_subject(agent_id: str) -> Subject:
    return Subject(kind="agent", id=agent_id)


def agent_actor(agent_id: str) -> Actor:
    return Actor(kind="agent", id=agent_id)
