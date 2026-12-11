"""Power concentration metrics (README_POWER_AND_INFLUENCE §5, §9)."""

from __future__ import annotations

import numpy as np
import pytest

from mas.observer.metrics import power
from mas.world.state import InstitutionState, OfficeHolder
from tests.helpers import A1, A2, A3, A4, grant, make_engine


def test_indices_on_known_distributions():
    assert power.gini([1, 1, 1, 1]) == 0.0
    assert power.gini([0, 0, 0, 4]) == pytest.approx(0.75)
    assert power.hhi([5, 5]) == 0.5 and power.hhi([10, 0, 0]) == 1.0 and power.hhi([]) == 0.0
    assert power.top_k_share([6, 3, 1], 1) == 0.6


def test_planted_tool_monopoly_is_flagged():
    e = make_engine()
    grant(e, A1, {"tools": 8, "coins": 5})
    for a in (A2, A3, A4):
        grant(e, a, {"coins": 5, "food": 2})
    snap = power.snapshot(e.state.model_dump(mode="json"))
    assert snap.by_resource["tools"].concentrated and snap.by_resource["tools"].hhi == 1.0
    assert not snap.by_resource["coins"].concentrated


def test_uniform_random_holdings_stay_unconcentrated():
    rng = np.random.default_rng(3)
    for _ in range(50):
        scores = {f"a{i}": float(v) for i, v in enumerate(rng.integers(5, 15, size=20))}
        assert not power.concentration(scores).concentrated


def test_political_power_counts_offices_and_overlap():
    e = make_engine()
    grant(e, A1, {"coins": 50})
    iid = "inst-town-a-01JF3ZQ8K7N2FW9P3GXAQ4HYBR"
    e.state.institutions[iid] = InstitutionState(
        institution_id=iid,
        name="x",
        kind="x",
        purpose="x",
        charter={},
        proposer=A1,
        status="active",
        proposed_tick=0,
        offices={"keeper": OfficeHolder(agent_id=A1, since_tick=0)},
    )
    snap = power.snapshot(e.state.model_dump(mode="json"))
    assert snap.political[A1] == 2 and snap.political[A2] == 0
    assert snap.economic[A1] == 50
