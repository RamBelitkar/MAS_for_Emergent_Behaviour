from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from mas.config.loader import (
    ConfigError,
    Layer,
    Merged,
    canonical_json,
    check_society,
    diff,
    load_experiment,
    load_observer,
    load_town,
    parse_set,
    redact,
    resolve_condition,
)


@pytest.fixture
def root(tmp_path: Path, configs_root: Path) -> Path:
    """A writable copy of configs/ so tests can break files."""
    dst = tmp_path / "configs"
    shutil.copytree(configs_root, dst)
    return dst


def test_all_shipped_town_configs_resolve(configs_root):
    for town in sorted((configs_root / "towns").glob("*.yaml")):
        r = load_town(town, root=configs_root)
        assert town.stem == r.config.town.town_id or town.stem.startswith(r.config.town.town_id + "-")
        assert r.hash.startswith("sha256:")


def test_layers_are_applied_in_documented_order(configs_root):
    r = load_town(configs_root / "towns/town-a.yaml", root=configs_root)
    assert r.config.simulation.seed == 12345  # from simulation/default.yaml
    assert r.config.world_template.id == "river_valley"  # included template
    assert {x.id for x in r.config.resources} >= {"food", "wood"}  # included economy file
    assert r.config.population.agent_kind == "mock"  # population file
    r2 = load_town(
        configs_root / "towns/town-a.yaml",
        root=configs_root,
        overrides={"simulation.seed": 7},
        sets={"simulation.seed": 9},
    )
    assert r2.config.simulation.seed == 9  # --set beats overrides


def test_population_override_switches_to_llm_and_loads_profiles(configs_root):
    r = load_town(
        configs_root / "towns/town-a.yaml",
        root=configs_root,
        sets={"town.population": "agents/populations/mixed_traits.yaml"},
    )
    assert set(r.config.model_profiles) == {"qwen3-8b", "mistral-7b", "embed-nomic"}


def test_hash_is_stable_and_sensitive(configs_root):
    town = configs_root / "towns/town-a.yaml"
    assert load_town(town, root=configs_root).hash == load_town(town, root=configs_root).hash
    assert (
        load_town(town, root=configs_root).hash
        != load_town(town, root=configs_root, sets={"scheduler.jitter": 3}).hash
    )


def test_unknown_key_reports_file_and_line(root):
    town = root / "towns/town-a.yaml"
    town.write_text(town.read_text().replace("  storage:", "  storge:"))
    with pytest.raises(ConfigError) as exc:
        load_town(town, root=root)
    problems = "\n".join(exc.value.problems)
    line = 1 + next(i for i, t in enumerate(town.read_text().splitlines()) if t.startswith("  storge:"))
    assert f"{town}:{line}: town.storge: unknown key" in problems


def test_error_in_included_file_points_to_that_file(root):
    world = root / "worlds/river_valley.yaml"
    world.write_text(world.read_text().replace("level: 40", "level: 400"))
    with pytest.raises(ConfigError) as exc:
        load_town(root / "towns/town-a.yaml", root=root)
    assert any(str(world) in p and "exceeds capacity" in p for p in exc.value.problems)


def test_missing_and_mismatched_profiles(root):
    with pytest.raises(ConfigError, match="model profile 'nope'"):
        load_town(root / "towns/town-a.yaml", root=root, sets={"population.model_assignment.profile": "nope"})
    with pytest.raises(ConfigError, match="needs 'decision'"):
        load_town(
            root / "towns/town-a.yaml", root=root, sets={"population.model_assignment.profile": "embed-nomic"}
        )


def test_cross_section_checks(root):
    with pytest.raises(ConfigError, match="unknown resource"):
        load_town(root / "towns/town-a.yaml", root=root, sets={"economy.starting_endowment": {"gold": 1}})
    with pytest.raises(ConfigError, match="role_mix must sum to 1"):
        load_town(
            root / "towns/town-a.yaml", root=root, sets={"population.role_mix": {"resident.generalist": 0.5}}
        )
    with pytest.raises(ConfigError, match=r"clashes with town\.api\.port"):
        load_town(root / "towns/town-a.yaml", root=root, sets={"network.listen.port": 8101})


def test_experiment_conditions_differ_only_by_overrides(configs_root):
    exp = configs_root / "experiments/dev-smoke.yaml"
    iso = resolve_condition(exp, "isolated", root=configs_root, same_host=True)
    con = resolve_condition(exp, "connected", root=configs_root, same_host=True)
    changes = diff(iso["town-b"].dump(), con["town-b"].dump())
    assert changes == [("network.topology", "none", "full_mesh")]
    assert iso["town-a"].config.simulation.seed == 1000
    assert resolve_condition(exp, "isolated", 1, root=configs_root)["town-a"].config.simulation.seed == 1001
    assert iso["town-a"].config.simulation.max_ticks == 200


def test_experiment_errors(configs_root, tmp_path):
    exp = configs_root / "experiments/dev-smoke.yaml"
    with pytest.raises(ConfigError, match="no condition"):
        resolve_condition(exp, "missing", root=configs_root)
    with pytest.raises(ValueError, match="out of range"):
        resolve_condition(exp, "isolated", 5, root=configs_root)
    bad = tmp_path / "exp.yaml"
    bad.write_text(exp.read_text().replace("network.topology: none", "towns.town-z.network.topology: none"))
    with pytest.raises(ConfigError, match="unknown town 'town-z'"):
        resolve_condition(bad, "isolated", root=configs_root)


def test_society_checks(configs_root):
    towns = {
        t: load_town(configs_root / f"towns/{t}.yaml", root=configs_root).config
        for t in ("town-a", "town-b", "town-c")
    }
    check_society(towns, same_host=True)
    # town-c forgets town-a: asymmetric and violates full mesh
    c_net = towns["town-c"].network
    assert c_net is not None
    towns["town-c"] = towns["town-c"].model_copy(
        update={
            "network": c_net.model_copy(update={"peers": [p for p in c_net.peers if p.town_id != "town-a"]})
        }
    )
    with pytest.raises(ConfigError) as exc:
        check_society(towns)
    text = "\n".join(exc.value.problems)
    assert "town-c: network.peers is missing town-a" in text
    assert "town-a lists town-c as a peer but not the other way round" in text
    # same host: two towns with the same port
    a = towns["town-a"]
    clash = {"town-a": a, "town-x": a.model_copy(update={"network": None})}
    with pytest.raises(ConfigError, match="already used"):
        check_society(clash, same_host=True)


def test_observer_and_experiment_files(configs_root):
    obs = load_observer(configs_root / "observer/default.yaml")
    assert obs.observer.mitigation.enabled is False
    assert load_experiment(configs_root / "experiments/dev-smoke.yaml").experiment.repeats == 2


def test_parse_set_and_redact():
    assert parse_set(["a.b=3", "c=[1, 2]", "d=on"]) == {"a.b": 3, "c": [1, 2], "d": True}
    with pytest.raises(ConfigError):
        parse_set(["novalue"])
    data = {"api_key": "s3cr3t", "api_key_env": "X_KEY", "nested": [{"token": "t"}]}
    assert redact(data) == {"api_key": "***", "api_key_env": "X_KEY", "nested": [{"token": "***"}]}


keys = st.sampled_from(["a", "b", "c"])
trees = st.recursive(st.integers(), lambda inner: st.dictionaries(keys, inner, max_size=3), max_leaves=8)


@given(st.dictionaries(keys, trees, max_size=3), st.dictionaries(keys, trees, max_size=3))
def test_merge_later_layer_wins(base, top):
    merged = Merged()
    merged.add(Layer("base", base))
    merged.add(Layer("top", top))

    def check(m, t):
        for k, v in t.items():
            if isinstance(v, dict) and isinstance(m.get(k), dict):
                check(m[k], v)
            else:
                assert m[k] == v

    check(merged.data, top)


@given(st.dictionaries(st.text(max_size=3), st.integers(), max_size=5))
def test_canonical_json_ignores_key_order(d):
    assert canonical_json(d) == canonical_json(dict(reversed(list(d.items()))))


def test_action_groups_resource_shorthand_and_correlations(root):
    from mas.contracts.actions import ActionType

    r = load_town(
        root / "towns/town-a.yaml", root=root, sets={"world_engine.actions_enabled": ["move", "trade"]}
    )
    assert r.config.world_engine.enabled_actions() == {
        ActionType.MOVE,
        ActionType.TRADE_PROPOSE,
        ActionType.TRADE_ACCEPT,
        ActionType.TRADE_REJECT,
        ActionType.TRADE_CANCEL,
    }
    with pytest.raises(ConfigError, match="neither an action type nor an action group"):
        load_town(root / "towns/town-a.yaml", root=root, sets={"world_engine.actions_enabled": ["teleport"]})
    (root / "economy/resources_basic.yaml").write_text(
        "resources: [food, wood, stone, herbs, tools, medicine, coins]\n"
    )
    assert load_town(root / "towns/town-a.yaml", root=root).config.resources[0].id == "food"
    with pytest.raises(ConfigError, match="matrix"):
        load_town(root / "towns/town-a.yaml", root=root, sets={"population.correlations": [[1.0]]})
