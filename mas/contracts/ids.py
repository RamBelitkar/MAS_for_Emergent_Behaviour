"""Identifier formats and ULID generation.

Formats are defined in docs/01-project/README_GLOSSARY.md §6. ULIDs sort by creation
time and need no central counter. For deterministic runs (mock agents, tests) pass a
seeded generator and an explicit timestamp so that IDs are reproducible.
"""

from __future__ import annotations

import time
from typing import Annotated

import numpy as np
from pydantic import StringConstraints

CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
# Simulated wall clock for deterministic IDs: tick t maps to SIM_EPOCH_MS + t * 1000.
SIM_EPOCH_MS = 1_767_225_600_000

ULID_RE = r"[0-7][0-9A-HJKMNP-TV-Z]{25}"
_SLUG = r"[a-z0-9]+(?:-[a-z0-9]+)*"
_TOWN = rf"town-{_SLUG}"


def _encode(value: int, length: int) -> str:
    chars = []
    for _ in range(length):
        chars.append(CROCKFORD[value & 31])
        value >>= 5
    return "".join(reversed(chars))


def new_ulid(rng: np.random.Generator | None = None, timestamp_ms: int | None = None) -> str:
    """Return a 26-character ULID.

    With ``rng`` and ``timestamp_ms`` given, the result is fully deterministic.
    """
    ts = int(time.time() * 1000) if timestamp_ms is None else timestamp_ms
    if not 0 <= ts < 2**48:
        raise ValueError("timestamp_ms out of ULID range")
    gen = rng if rng is not None else np.random.default_rng()
    hi = int(gen.integers(0, 2**40, dtype=np.uint64))
    lo = int(gen.integers(0, 2**40, dtype=np.uint64))
    return _encode(ts, 10) + _encode((hi << 40) | lo, 16)


def new_id(prefix: str, rng: np.random.Generator | None = None, timestamp_ms: int | None = None) -> str:
    """Return ``<prefix>-<ulid>``, e.g. ``new_id("evt")``."""
    return f"{prefix}-{new_ulid(rng, timestamp_ms)}"


def _prefixed(prefix: str) -> str:
    return rf"^{prefix}-{ULID_RE}$"


# ---------------------------------------------------------------- type aliases
TownId = Annotated[str, StringConstraints(pattern=rf"^{_TOWN}$")]
AgentId = Annotated[str, StringConstraints(pattern=rf"^agent-{_TOWN}-\d{{3,}}$")]
SimulationId = Annotated[
    str, StringConstraints(pattern=rf"^(society-run-\d{{3,}}(?:-[a-z0-9]+)*|run-{ULID_RE})$")
]
LocationId = Annotated[str, StringConstraints(pattern=rf"^loc-{_SLUG}$")]
NodeId = Annotated[str, StringConstraints(pattern=rf"^node-{_SLUG}$")]
InstitutionId = Annotated[str, StringConstraints(pattern=rf"^inst-{_TOWN}-{ULID_RE}$")]

EventId = Annotated[str, StringConstraints(pattern=_prefixed("evt"))]
MessageId = Annotated[str, StringConstraints(pattern=_prefixed("msg"))]
ProposalId = Annotated[str, StringConstraints(pattern=_prefixed("prop"))]
TxId = Annotated[str, StringConstraints(pattern=_prefixed("tx"))]
MemoryId = Annotated[str, StringConstraints(pattern=_prefixed("mem"))]
GoalId = Annotated[str, StringConstraints(pattern=_prefixed("goal"))]
BeliefId = Annotated[str, StringConstraints(pattern=_prefixed("blf"))]
RuleId = Annotated[str, StringConstraints(pattern=_prefixed("rule"))]
CommitmentId = Annotated[str, StringConstraints(pattern=_prefixed("cmt"))]
OrderId = Annotated[str, StringConstraints(pattern=_prefixed("ord"))]
StructureId = Annotated[str, StringConstraints(pattern=_prefixed("struct"))]
GovProposalId = Annotated[str, StringConstraints(pattern=_prefixed("gprop"))]
CheckpointId = Annotated[str, StringConstraints(pattern=_prefixed("ckpt"))]
EnvelopeId = Annotated[str, StringConstraints(pattern=_prefixed("env"))]
PatternId = Annotated[str, StringConstraints(pattern=_prefixed("pat"))]
VectorId = Annotated[str, StringConstraints(pattern=_prefixed("vec"))]

# Any ULID-based reference (used for causal links that may point to several kinds).
UlidRef = Annotated[str, StringConstraints(pattern=rf"^[a-z]+(?:-{_TOWN})?-{ULID_RE}$")]

# Recipes, resources, offices, markets: short config-defined slugs.
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]
