"""The monitor on a real mock town, out of sample (README_PREDICTION_ENGINE §9).

The logistic weights were fitted on a town-a run; this checks other towns and seeds (about 6 s each).
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest
from observer.config import ObserverConfig
from observer.monitor import Monitor
from observer.store import ObserverStore

from mas.config.loader import load_town
from mas.town.runtime import TownRuntime
from mas.town.sample import sample

CONFIGS = Path(__file__).resolve().parents[2] / "configs"


@pytest.mark.parametrize(("town", "seed"), [("town-b", 11), ("town-c", 23)])
def test_predictor_out_of_sample(tmp_path, town: str, seed: int) -> None:
    res = load_town(
        CONFIGS / "towns" / f"{town}.yaml",
        root=CONFIGS,
        sets={"population.agent_kind": "mock", "simulation.seed": seed},
    )
    rt = TownRuntime.create(res, tmp_path / "t.db")
    first = [True]

    def smp():  # type: ignore[no-untyped-def]
        em = sample(rt, with_map=first[0])
        first[0] = False
        return em

    rt.sampler, rt.sample_every = smp, 10
    for _ in range(800):
        rt.step()
    mon = Monitor(ObserverConfig(), ObserverStore(":memory:"))
    evs = rt.store.page(0, [], 10**7)
    mon.on_events(rt.simulation_id, town, [e.model_dump(mode="json") for e in evs])
    rt.close()
    pred = mon.summary(rt.simulation_id)["prediction"]
    assert pred["tp"] + pred["fn"] >= 10, pred  # enough incapacitations to score
    assert pred["precision"] >= 0.8, pred
    assert pred["recall"] >= 0.9, pred
    assert pred["mean_lead_time"] >= 5, pred
    found = Counter(p["detector"] for p in mon.store.outputs(rt.simulation_id, "pattern", limit=5000))
    assert "collusion" not in found  # mock agents have no cartel
