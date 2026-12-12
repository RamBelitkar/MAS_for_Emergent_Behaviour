"""Experiment harness units (README_EXPERIMENT_PROTOCOL §4, §6; README_REPRODUCIBILITY §3)."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from scipy import stats as sps

from mas.experiments import manifest as mf
from mas.experiments import stats
from mas.experiments.review import OUTCOME_WORDS, outcome_terms, review
from mas.experiments.runner import plan, simulation_id

CONFIGS = Path(__file__).resolve().parents[3] / "configs"
DEV = CONFIGS / "experiments" / "dev-smoke.yaml"


# ---------------------------------------------------------------- statistics
def test_welch_matches_scipy_and_mann_whitney_exact():
    a, b = [1.0, 2.0, 3.0, 4.0], [2.5, 3.5, 5.0, 6.5, 7.0]
    t, p = stats.welch(a, b)
    ref = sps.ttest_ind(b, a, equal_var=False)
    assert t == pytest.approx(ref.statistic) and p == pytest.approx(ref.pvalue)
    u, pu = stats.mann_whitney([0, 0, 0], [1, 2, 3])
    assert u == 9 and pu == pytest.approx(0.1)  # smallest exact p for 3 vs 3


def test_holm_step_down():
    adj = stats.holm([0.01, 0.04, 0.03, None])
    assert adj[0] == pytest.approx(0.03) and adj[2] == pytest.approx(0.06) and adj[1] == pytest.approx(0.06)
    assert adj[3] is None


def test_bootstrap_ci_is_seeded_and_covers_the_difference():
    a, b = [1.0, 1.2, 0.9, 1.1], [2.0, 2.2, 1.9, 2.1]
    ci1, ci2 = stats.bootstrap_ci(a, b, seed=7), stats.bootstrap_ci(a, b, seed=7)
    assert ci1 == ci2 and ci1[0] < 1.0 < ci1[1]
    c = stats.compare("m", "x", a, "y", b)
    assert c.diff == pytest.approx(1.0) and c.hedges_g is not None and c.hedges_g > 3


def test_degenerate_samples():
    assert stats.welch([0, 0, 0], [0, 0, 0]) == (None, 1.0)
    t, p = stats.welch([0, 0, 0], [1, 1, 1])
    assert math.isinf(t) and p == 0.0
    assert stats.hedges_g([1.0], [2.0]) is None


# ---------------------------------------------------------------- review
def test_review_passes_dev_smoke():
    rep = review(DEV, root=CONFIGS)
    assert rep.ok, rep.findings
    assert all(k == "network.topology" for d in rep.diffs.values() for k, _, _ in d)


def test_review_fails_on_a_prompt_with_an_outcome_word(tmp_path):
    bad = tmp_path / "prompt.txt"
    bad.write_text("You live in Ashford. Try to cooperate with your neighbours.")
    rep = review(DEV, root=CONFIGS, prompt_files=[bad])
    assert not rep.ok
    assert [f.detail for f in rep.findings if f.check == "outcome_words"] == ["cooperate"]


def test_review_covers_per_town_overrides(tmp_path):
    exp = tmp_path / "exp.yaml"
    exp.write_text(
        DEV.read_text().replace(
            "overrides: { network.topology: full_mesh }",
            "overrides: { network.topology: full_mesh, towns.town-a.world.resource_level: scarce }",
        )
    )
    # town-a's resource level differs between conditions; declared (per town) in one of them: covered
    rep = review(exp, root=CONFIGS)
    assert rep.ok, rep.findings
    assert rep.diffs["connected vs isolated / town-b"] == [("network.topology", "full_mesh", "none")]
    assert ("world.resource_level", "normal", "scarce") in rep.diffs["connected vs isolated / town-a"] or (
        "world.resource_level",
        "scarce",
        "normal",
    ) in rep.diffs["connected vs isolated / town-a"]


def test_outcome_words_list_matches_the_prompt_hygiene_test():
    from tests.unit.agents.test_prompts import OUTCOME_WORDS as TEST_WORDS

    assert OUTCOME_WORDS.pattern == TEST_WORDS.pattern
    assert outcome_terms("They formed a Cartel and a government.") == ["cartel", "government"]


# ---------------------------------------------------------------- plan and manifest
def test_plan_is_seeded_random_and_complete():
    exp, specs = plan(DEV, root=CONFIGS)
    pairs = sorted((s.condition, s.repeat) for s in specs)
    assert pairs == sorted((c.id, r) for c in exp.conditions for r in range(exp.repeats))
    assert [s.simulation_id for s in plan(DEV, root=CONFIGS)[1]] == [s.simulation_id for s in specs]
    assert simulation_id("dev-smoke", "isolated", 1000) == "society-run-1000-dev-smoke-isolated"
    assert {s.seed for s in specs if s.repeat == 1} == {exp.seed_for(1)}


def test_manifest_fields_and_dirty_refusal():
    _, specs = plan(DEV, root=CONFIGS)
    s = specs[0]
    man = mf.build(
        simulation_id=s.simulation_id,
        experiment_file=DEV,
        experiment={"id": s.experiment_id, "condition": s.condition, "repeat": s.repeat},
        towns=s.towns,
        seed=s.seed,
        max_ticks=200,
    )
    assert mf.validate(man) == []
    assert set(man["config"]["town_hashes"]) == {"town-a", "town-b", "town-c"}
    assert man["models"][0]["provider"] == "mock" and man["prompts"]["decision"].startswith("decide-")
    assert any(k.endswith("towns/town-a.yaml") for k in man["config"]["files"])
    man["code"]["dirty"] = True
    assert any("dirty" in p for p in mf.validate(man, registered=True))
    assert mf.validate(man) == []  # development runs may use uncommitted code (recorded)
    del man["seeds"]
    assert mf.validate(man) == ["missing field 'seeds'"]
