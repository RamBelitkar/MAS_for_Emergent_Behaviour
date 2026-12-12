"""The lab file: one shared description of a multi-PC run (README_DEPLOYMENT §3).

``configs/lab/lab.yaml`` names every town PC and the observer PC with its LAN address, port and
public key. ``python -m mas.lab init`` writes it and derives each town's config and the observer
config from it, so the addresses and keys are typed once.
"""

from __future__ import annotations

from pydantic import Field, model_validator

from mas.contracts.base import Contract
from mas.contracts.config.sections import Port, PublicKey
from mas.contracts.ids import SimulationId, TownId


class LabTown(Contract):
    town_id: TownId
    host: str = Field(min_length=1)
    port: Port = 8201
    public_key: PublicKey
    template: str = Field(min_length=1)  # town config the lab config is derived from


class LabObserver(Contract):
    host: str = Field(min_length=1)
    port: Port = 8301
    public_key: PublicKey


class LabConfig(Contract):
    run_id: SimulationId
    code_commit: str | None = None  # commit of the PC that ran init (doctor compares)
    start_gate_s: int = Field(default=600, ge=0)
    towns: list[LabTown] = Field(min_length=1)
    observer: LabObserver | None = None

    @model_validator(mode="after")
    def _unique(self) -> LabConfig:
        ids = [t.town_id for t in self.towns]
        if len(set(ids)) != len(ids):
            raise ValueError("town ids must be unique")
        endpoints = [(t.host, t.port) for t in self.towns]
        if len(set(endpoints)) != len(endpoints):
            raise ValueError("two towns share a host and port")
        return self

    def town(self, town_id: str) -> LabTown:
        for t in self.towns:
            if t.town_id == town_id:
                return t
        raise KeyError(town_id)
