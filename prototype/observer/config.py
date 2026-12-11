"""Observer configuration (README_OBSERVER_SYSTEM §10, README_EMERGENCE_ENGINE §8)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Endpoint(_M):
    host: str = "127.0.0.1"
    port: int


class TownKey(_M):
    town_id: str
    public_key: str  # "ed25519:<base64>" or "ed25519:file:<path>"


class Thresholds(_M):
    gini: float = 0.5
    top1_share: float = 0.4
    hhi: float = 0.5
    min_windows: int = 3
    cartel_in_group_share: float = 0.8
    cartel_min_trades: int = 6
    cooperation_rate: float = 0.7
    reciprocity: float = 0.4
    institution_min_members: int = 3
    institution_min_ticks: int = 50
    exclusion_median_degree: float = 2.0
    diversity_drop: float = 0.5
    node_low: float = 0.2
    node_low_samples: int = 3
    dol_index: float = 0.6
    price_cv: float = 0.1
    price_min_fills: int = 5
    theft_streak: int = 2


class ObserverConfig(_M):
    listen: Endpoint = Endpoint(host="0.0.0.0", port=8301)
    api: Endpoint = Endpoint(host="127.0.0.1", port=8302)
    storage: str = "data/observer.sqlite"
    identity_key: str = "keys/observer.ed25519"
    towns: list[TownKey] = Field(default_factory=list)
    metrics_window_ticks: int = 50
    metrics_step_ticks: int = 10
    prediction_horizon_ticks: int = 30
    risk_alarm: float = 0.5
    # the prototype's "governor", now recommendations only: mitigation is a separate condition (M8)
    recommendations: bool = True
    thresholds: Thresholds = Field(default_factory=Thresholds)
    base: Path = Path(".")

    @classmethod
    def load(cls, path: Path | str, **overrides: Any) -> ObserverConfig:
        p = Path(path)
        data = yaml.safe_load(p.read_text()) or {}
        data.update(overrides)
        cfg = cls.model_validate(data)
        cfg.base = p.resolve().parent.parent  # configs/observer.yaml → paths relative to its parent
        return cfg

    def path(self, p: str) -> Path:
        q = Path(p)
        return q if q.is_absolute() else self.base / q
