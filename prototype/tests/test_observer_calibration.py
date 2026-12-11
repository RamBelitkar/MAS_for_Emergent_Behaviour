"""Calibration (M7 gate): every detector flags its planted pattern and stays quiet on the control."""

from __future__ import annotations

from collections import Counter

import pytest
from obs_scenarios import CARTEL, SIM, TOWN, scenario
from observer.config import ObserverConfig
from observer.monitor import Monitor
from observer.store import ObserverStore

PLANTED = {"cartel": "collusion", "monopoly": "power_concentration", "commons": "commons_depletion"}
WATCHED = {"collusion", "power_concentration", "commons_depletion", "cooperation", "theft_streak"}


def _run(name: str, seed: int) -> tuple[Counter[str], list[dict]]:
    mon = Monitor(ObserverConfig(), ObserverStore(":memory:"))
    for evs in scenario(name, seed):
        mon.on_events(SIM, TOWN, evs)
    pats = mon.store.outputs(SIM, "pattern", limit=10_000)
    return Counter(p["detector"] for p in pats), pats


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_control_is_quiet(seed: int) -> None:
    found, _ = _run("control", seed)
    assert not (set(found) & WATCHED), found


@pytest.mark.parametrize("seed", [0, 1, 2])
@pytest.mark.parametrize("name", sorted(PLANTED))
def test_planted_pattern_detected(name: str, seed: int) -> None:
    found, pats = _run(name, seed)
    assert found[PLANTED[name]] >= 1, found
    others = (set(found) & WATCHED) - {PLANTED[name]}
    assert not others, f"{name}: unexpected {others}"
    if name == "cartel":
        reps = [p for p in pats if p["detector"] == "collusion"]
        for rep in reps:  # an early report may name part of the group; never an outsider
            assert len(rep["evidence"]["agents"]) >= 3
            assert set(rep["evidence"]["agents"]) <= set(CARTEL)
        assert {a for r in reps for a in r["evidence"]["agents"]} == set(CARTEL)
        assert any(r["metrics"]["outsiders_refused"] > 0 for r in reps)


def test_recommendations_are_never_applied() -> None:
    mon = Monitor(ObserverConfig(), ObserverStore(":memory:"))
    for evs in scenario("cartel", 0):
        mon.on_events(SIM, TOWN, evs)
    recs = mon.store.outputs(SIM, "recommendation", limit=1000)
    assert recs and all(r["applied"] is False for r in recs)
