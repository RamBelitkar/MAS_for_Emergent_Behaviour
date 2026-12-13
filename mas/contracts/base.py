"""Base classes shared by all contracts."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class Contract(BaseModel):
    """Strict data shape: unknown fields are an error."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class FrozenContract(Contract):
    """Immutable contract (events, outcomes)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True, frozen=True)


Unit = Annotated[float, Field(ge=0.0, le=1.0)]
"""A value in [0, 1] (needs, traits, confidence, trust)."""

NonNegInt = Annotated[int, Field(ge=0)]
PosInt = Annotated[int, Field(ge=1)]

Items = dict[str, Annotated[int, Field(ge=1)]]
"""Resource name -> positive quantity, e.g. ``{"food": 2}``."""

IntentSummary = Annotated[str, Field(max_length=200)]
"""Short decision summary; never chain-of-thought (README_EVENT_PROTOCOL §7)."""
