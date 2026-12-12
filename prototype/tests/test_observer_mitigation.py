"""Mitigation end to end (README_MITIGATION_ENGINE §9, M8).

Observer policy → signed intervention frame on the town's own link → town handler (double opt-in)
→ World Engine. Off by default: no frame is ever sent unless ``mitigation.enabled``; a town whose
config allows nothing rejects every frame; an applied intervention is in both logs.
"""

from __future__ import annotations

import asyncio
import json
import socket
from pathlib import Path

from observer import crypto
from observer.config import ObserverConfig
from observer.ingest import Ingest
from observer.mitigation import MitigationPolicy
from observer.monitor import Monitor
from observer.store import ObserverStore
from websockets.asyncio.server import ServerConnection

from mas.config.loader import load_town
from mas.contracts.config import ObserverMitigation
from mas.net.signing import Signer
from mas.town.observer_link import ObserverLink
from mas.town.runtime import TownRuntime

CONFIGS = Path(__file__).resolve().parents[2] / "configs"
POLICY = {
    "enabled": True,
    "policy": [
        {
            "id": "notice-at-20",
            "trigger": {"kind": "schedule", "tick": 20},
            "action": {"type": "information_injection", "parameters": {"resource": "food"}},
            "max_per_run": 1,
        }
    ],
}


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _town(tmp: Path, allowed: list[str]) -> TownRuntime:
    res = load_town(
        CONFIGS / "towns" / "town-a.yaml",
        root=CONFIGS,
        sets={"population.agent_kind": "mock", "population.count": 8, "mitigation.allowed_types": allowed},
    )
    return TownRuntime.create(res, tmp / "town.db")


async def _until(cond, timeout: float = 15.0) -> None:  # type: ignore[no-untyped-def]
    for _ in range(int(timeout / 0.05)):
        if cond():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("timed out")


def _run(tmp_path: Path, monkeypatch, *, enabled: bool, allowed: list[str]):  # type: ignore[no-untyped-def]
    sent: list[str] = []
    orig = ServerConnection.send

    async def send(self, message, *a, **kw):  # type: ignore[no-untyped-def]
        sent.append(json.loads(message)["kind"])
        return await orig(self, message, *a, **kw)

    monkeypatch.setattr(ServerConnection, "send", send)
    town_key, obs_key = Signer.generate(), Signer.generate()
    cfg = ObserverConfig(mitigation=ObserverMitigation.model_validate(POLICY if enabled else {}))
    store = ObserverStore(str(tmp_path / "observer.sqlite"))
    mon = Monitor(cfg, store)
    port = _port()
    out: dict[str, object] = {}

    async def main() -> None:
        rt = _town(tmp_path, allowed)
        link = ObserverLink(
            rt,
            f"ws://127.0.0.1:{port}",
            crypto.decode_public(obs_key.public),
            town_key,
            sample_every=5,
            batch_size=50,
            retry_s=0.2,
        )
        ing = Ingest(
            store,
            {"town-a": crypto.decode_public(town_key.public)},
            crypto.Signer(obs_key.key),
            mon.on_events,
        )
        if cfg.mitigation.enabled:
            mon.dispatch = ing.send_intervention
        await ing.start("127.0.0.1", port)
        link.start()
        await _until(lambda: link.connected)
        for _ in range(60):
            await rt.astep()
            await asyncio.sleep(0.005)  # let frames flow both ways, as between ticks of a real run
        await _until(lambda: store.last_seq(rt.simulation_id, "town-a") == rt.store.last_sequence())
        out["town"] = [
            e.model_dump(mode="json") for e in rt.store.events() if e.event_type.startswith("mitigation.")
        ]
        out["observer"] = [
            e
            for e in store.events(rt.simulation_id, limit=10**6)
            if e["event_type"].startswith("mitigation.")
        ]
        out["decisions"] = store.outputs(rt.simulation_id, "intervention")
        out["board"] = [p.text for p in rt.engine.state.board if p.sender == "town-records"]
        await link.stop()
        await ing.stop()
        rt.close()

    asyncio.run(main())
    return sent, out


def test_off_by_default_sends_nothing(tmp_path, monkeypatch) -> None:
    sent, out = _run(tmp_path, monkeypatch, enabled=False, allowed=["information_injection"])
    assert "intervention" not in sent
    assert out["decisions"] == [] and out["town"] == [] and out["board"] == []


def test_town_without_opt_in_rejects(tmp_path, monkeypatch) -> None:
    sent, out = _run(tmp_path, monkeypatch, enabled=True, allowed=[])
    assert sent.count("intervention") == 1
    assert [e["event_type"] for e in out["town"]] == ["mitigation.intervention_rejected"]
    assert out["town"][0]["payload"]["reason"] == "not_allowed"
    assert out["observer"] == out["town"]  # the rejection reached the observer's log too
    assert out["board"] == []


def test_double_opt_in_applies_and_both_logs_have_it(tmp_path, monkeypatch) -> None:
    sent, out = _run(tmp_path, monkeypatch, enabled=True, allowed=["information_injection"])
    assert sent.count("intervention") == 1
    [d] = out["decisions"]
    assert d["sent"] and d["policy_rule"] == "notice-at-20" and d["tick"] >= 20
    [applied] = out["town"]
    assert applied["event_type"] == "mitigation.intervention_applied"
    assert applied["actor"]["kind"] == "mitigation"
    assert applied["payload"]["intervention_id"] == d["intervention_id"]
    assert out["observer"] == out["town"]
    assert len(out["board"]) == 1 and out["board"][0].startswith("Town Records: the food source")


def test_policy_cooldown_and_cap() -> None:
    pol = MitigationPolicy(
        ObserverMitigation.model_validate(
            {
                "enabled": True,
                "policy": [
                    {
                        "trigger": {
                            "kind": "detector",
                            "detector": "power_concentration",
                            "min_confidence": 0.5,
                        },
                        "action": {"type": "transparency"},
                        "cooldown_ticks": 100,
                        "max_per_run": 2,
                    }
                ],
            }
        )
    )
    rep = {"detector": "power_concentration", "confidence": 0.9, "pattern_id": "pat-1"}
    low = {**rep, "confidence": 0.2}
    assert pol.on_output("s", "pattern", 10, low, "town-a") == []
    assert len(pol.on_output("s", "pattern", 10, rep, "town-a")) == 1
    assert pol.on_output("s", "pattern", 50, rep, "town-a") == []  # cooldown
    assert len(pol.on_output("s", "pattern", 60, rep, "town-b")) == 1  # other town
    assert pol.on_output("s", "pattern", 300, rep, "town-a") == []  # cap of 2 per run reached
    assert pol.on_output("s", "pattern", 300, rep, None) == []  # society scope never triggers
    off = MitigationPolicy(ObserverMitigation())
    assert off.on_output("s", "pattern", 10, rep, "town-a") == [] and off.on_tick("s", "town-a", 500) == []
