"""M8 acceptance (README_EXPERIMENT_PROTOCOL §10, README_REPRODUCIBILITY §6, README_DATA_COLLECTION §8).

A full experiment (2 conditions x 3 repeats, mock agents, 3 town processes + an observer per run)
runs from one command and produces a report from exported data; the export verifies; an isolated
run re-runs from its manifest with an identical event log. About 40 s.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mas.experiments.__main__ import main

CONFIGS = Path(__file__).resolve().parents[2] / "configs"

pytestmark = pytest.mark.distributed


def test_experiment_end_to_end(tmp_path) -> None:
    exp = tmp_path / "accept.yaml"
    exp.write_text(
        (CONFIGS / "experiments" / "dev-smoke.yaml")
        .read_text()
        .replace("id: dev-smoke", "id: accept-test")
        .replace("max_ticks: 200", "max_ticks: 100")
    )
    runs, data = tmp_path / "runs", tmp_path / "datasets"
    code = main(
        ["run", str(exp), "--root", str(CONFIGS), "--runs-dir", str(runs), "--datasets-dir", str(data)]
    )
    assert code == 0
    d = data / "accept-test"
    order = json.loads((d / "runs.json").read_text())
    assert len(order) == 6 and all(r["ok"] for r in order)
    assert sorted((r["condition"], r["repeat"]) for r in order) == sorted(
        (c, r) for c in ("isolated", "connected") for r in range(3)
    )
    report = (d / "REPORT.md").read_text()
    assert "| cross_town_tie_share | isolated → connected | 3/3 |" in report
    assert "| cross_town_messages | isolated → connected | 3/3 |" in report
    assert (d / "DATASET_CARD.md").exists() and (data / "schema" / "metrics.schema.json").exists()
    results = json.loads((d / "results.json").read_text())
    msgs = {r["condition"]: [] for r in results["runs"]}
    for r in results["runs"]:
        msgs[r["condition"]].append(r["values"]["cross_town_messages"])
    assert all(
        v == 0 for v in msgs["isolated"]
    )  # the manipulation check: no cross-town contact when isolated
    assert main(["export", *(str(p) for p in sorted(runs.iterdir())), "--datasets-dir", str(data)]) == 0
    from mas.datasets.__main__ import main as datasets_main

    assert datasets_main(["verify", str(d)]) == 0
    for run in runs.iterdir():  # every stored checkpoint reached the observer with the same state hash
        cps = json.loads((run / "health.json").read_text())["checkpoints"]
        assert all(c["compared"] > 0 and not c["mismatched"] and not c["missing"] for c in cps.values()), cps
    isolated = next(r for r in order if r["condition"] == "isolated")
    manifest = runs / isolated["simulation_id"] / "manifest.json"
    assert main(["rerun", str(manifest), "--verify-exact", "--allow-drift"]) == 0
    rr = json.loads((runs / isolated["simulation_id"] / "rerun" / "rerun.json").read_text())
    assert rr["identical"] and rr["exact_expected"]
