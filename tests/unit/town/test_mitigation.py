"""Town-side mitigation (README_MITIGATION_ENGINE §9): double opt-in, World Engine application, replay."""

from __future__ import annotations

from pathlib import Path

from mas.config.loader import load_town
from mas.storage.store import TownStore
from mas.town.mitigation import MitigationHandler
from mas.town.replay import verify
from mas.town.runtime import TownRuntime

CONFIGS = Path(__file__).resolve().parents[3] / "configs"


def _rt(tmp_path: Path, allowed: list[str] | None = None) -> TownRuntime:
    sets = {"population.agent_kind": "mock"}
    if allowed is not None:
        sets["mitigation.allowed_types"] = allowed
    res = load_town(CONFIGS / "towns" / "town-a.yaml", root=CONFIGS, sets=sets)
    return TownRuntime.create(res, tmp_path / "t.db")


def frame(kind: str, n: int = 1, **params: object) -> dict[str, object]:
    return {
        "kind": "intervention",
        "intervention_id": f"iv-test-{kind[:8]}-{n}",
        "intervention_type": kind,
        "policy_rule": "test-rule",
        "trigger": {"kind": "schedule", "tick": 5},
        "parameters": params,
    }


def _types(rt: TownRuntime) -> list[str]:
    return [e.event_type for e in rt.store.events() if e.event_type.startswith("mitigation.")]


def test_disabled_by_default_rejects_everything(tmp_path):
    rt = _rt(tmp_path)
    h = MitigationHandler(rt)
    assert rt.cfg.mitigation.allowed_types == []
    for kind in ("information_injection", "transparency", "resource_relief", "rule_change"):
        ok, reason = h.submit(frame(kind))
        assert not ok and reason == "not_allowed"
    rt.mitigation = h
    for _ in range(3):
        rt.step()
    assert _types(rt) == ["mitigation.intervention_rejected"] * 4
    assert not any(e.event_type == "mitigation.intervention_applied" for e in rt.store.events())
    rt.close()


def test_only_allowed_and_implemented_types(tmp_path):
    rt = _rt(tmp_path, ["information_injection", "rule_change"])
    h = MitigationHandler(rt)
    assert h.submit(frame("transparency")) == (False, "type_not_allowed")
    assert h.submit(frame("rule_change")) == (False, "not_implemented")
    bad = frame("information_injection")
    bad["intervention_id"] = "not an id"
    assert h.submit(bad) == (False, "invalid")
    assert h.submit(frame("information_injection")) == (True, "queued")
    assert h.submit(frame("information_injection")) == (True, "duplicate")
    rt.close()


def test_applied_through_the_world_and_replayable(tmp_path):
    rt = _rt(tmp_path, ["information_injection", "transparency", "resource_relief"])
    rt.mitigation = MitigationHandler(rt)
    for _ in range(40):
        rt.step()
    food_before = rt.engine.state.total("food")
    assert rt.mitigation.submit(frame("information_injection", resource="wood"))[0]
    assert rt.mitigation.submit(frame("transparency"))[0]
    assert rt.mitigation.submit(frame("resource_relief", need_over=0.0, qty=2, max_agents=5))[0]
    rt.step()
    applied = [e for e in rt.store.events() if e.event_type == "mitigation.intervention_applied"]
    assert [e.payload["intervention_type"] for e in applied] == [
        "information_injection",
        "transparency",
        "resource_relief",
    ]
    assert all(e.actor.kind == "mitigation" for e in applied)
    posts = [p for p in rt.engine.state.board if p.sender == "town-records"]
    assert len(posts) == 2 and posts[0].text.startswith("Town Records: the wood source")
    aid = applied[2].payload["effects"]["agents"]
    assert len(aid) == 5
    gifts = [
        e for e in rt.store.events() if e.event_type == "economy.transfer_made" and e.payload["kind"] == "aid"
    ]
    assert len(gifts) == 5
    assert rt.engine.state.total("food") >= food_before  # aid added food (some may be eaten this tick)
    assert rt.engine.state.created["food"]["aid"] == 10
    for _ in range(20):
        rt.step()
    db = rt.store.path if hasattr(rt.store, "path") else tmp_path / "t.db"
    cfg = rt.cfg
    rt.close()
    store = TownStore(db, readonly=True)
    res = load_town(
        CONFIGS / "towns" / "town-a.yaml",
        root=CONFIGS,
        sets={
            "population.agent_kind": "mock",
            "mitigation.allowed_types": ["information_injection", "transparency", "resource_relief"],
        },
    )
    assert res.config == cfg
    report = verify(store, res)
    store.close()
    assert report.ok, report.mismatches
