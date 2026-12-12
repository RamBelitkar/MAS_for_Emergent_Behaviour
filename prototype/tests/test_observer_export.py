"""Dataset export, integrity check, re-import and predictor training (README_DATA_COLLECTION §5-8,
README_PREDICTION_ENGINE §5; M8). Two short mock runs are recorded in-process (about 10 s)."""

from __future__ import annotations

import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from observer.config import ObserverConfig
from observer.export import export, metric_rows, reimport
from observer.monitor import Monitor
from observer.predictor import load_model
from observer.store import ObserverStore
from observer.train import train

from mas.config.loader import load_town
from mas.datasets.verify import verify
from mas.town.runtime import TownRuntime
from mas.town.sample import sample

CONFIGS = Path(__file__).resolve().parents[2] / "configs"


def _record(tmp: Path, seed: int, ticks: int = 600) -> tuple[ObserverStore, str]:
    res = load_town(
        CONFIGS / "towns" / "town-a.yaml",
        root=CONFIGS,
        sets={"population.agent_kind": "mock", "simulation.seed": seed},
    )
    rt = TownRuntime.create(res, tmp / f"town-{seed}.db", simulation_id=f"society-run-{seed:03d}-test")
    first = [True]

    def smp():  # type: ignore[no-untyped-def]
        em = sample(rt, with_map=first[0])
        first[0] = False
        return em

    rt.sampler, rt.sample_every = smp, 10
    for _ in range(ticks):
        rt.step()
    store = ObserverStore(tmp / f"obs-{seed}.sqlite")
    store.add_events(
        rt.simulation_id, "town-a", [e.model_dump(mode="json") for e in rt.store.page(0, [], 10**7)]
    )
    sim = rt.simulation_id
    rt.close()
    return store, sim


@pytest.fixture(scope="module")
def datasets(tmp_path_factory) -> list[Path]:  # type: ignore[no-untyped-def]
    tmp = tmp_path_factory.mktemp("export")
    out = []
    for seed in (31, 32):
        store, sim = _record(tmp, seed)
        d = tmp / "datasets" / "test-exp" / "base" / sim
        rh = export(
            store,
            ObserverConfig(),
            sim,
            d,
            manifest={"simulation_id": sim, "experiment": {"id": "test-exp"}},
            expect={"town-a": store.last_seq(sim, "town-a")},
        )
        assert not rh["degraded"], rh
        store.close()
        out.append(d)
    return out


def test_layout_and_integrity(datasets) -> None:
    d = datasets[0]
    man = json.loads((d / "manifest.json").read_text())
    for f in (
        "metrics.parquet",
        "patterns.parquet",
        "predictions.parquet",
        "run_health.json",
        "tables/agents.parquet",
        "tables/trades.parquet",
        "csv/metrics.csv",
    ):
        assert f in man["files"], f
    assert any(k.startswith("events/town-a/") for k in man["files"])
    assert all(r.ok for r in verify(d))
    # every event is exported exactly once
    n = sum(pq.read_metadata(p).num_rows for p in (d / "events").rglob("*.parquet"))
    assert n == man["counts"]["events"]


def test_verify_detects_a_modified_file(datasets, tmp_path) -> None:
    import shutil

    copy = tmp_path / "copy"
    shutil.copytree(datasets[1], copy)
    with (copy / "csv" / "metrics.csv").open("a") as fh:
        fh.write("tampered\n")
    [rep] = verify(copy)
    assert not rep.ok and any("modified: csv/metrics.csv" in p for p in rep.problems)


def test_reimport_reproduces_the_metrics(datasets, tmp_path) -> None:
    d = datasets[0]
    store = ObserverStore(tmp_path / "re.sqlite")
    sim = reimport(d, store, ObserverConfig())
    got = metric_rows(store, sim)
    want = pq.read_table(d / "metrics.parquet").to_pylist()
    assert len(got) == len(want) > 10
    for g, w in zip(got, want, strict=True):
        assert {k: g[k] for k in g if k in w} == {k: w[k] for k in g if k in w}


def test_train_split_by_run_and_model_loads(datasets, tmp_path) -> None:
    model = train(datasets)
    ev = model["evaluation"]
    assert ev["split"] == "leave-one-run-out" and len(ev["folds"]) == 2
    assert {f["held_out"] for f in ev["folds"]} == {d.name for d in datasets}
    assert ev["pooled"]["logit-trained"]["positives"] > 0
    path = tmp_path / "m.json"
    path.write_text(json.dumps(model))
    loaded = load_model(path)
    mon = Monitor(ObserverConfig(prediction_model=str(path)), ObserverStore(":memory:"))
    assert mon.run("x").predictor.model_id == loaded["model_id"] == "logit-2"
