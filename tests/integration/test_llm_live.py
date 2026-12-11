"""M3 gate against a real model server (marker ``llm``; skipped when Ollama is not reachable).

Run: .venv/bin/python -m pytest -m llm -s tests/integration/test_llm_live.py
Needs: ollama serve; ollama pull qwen2.5:3b-instruct; ollama pull nomic-embed-text
"""

from __future__ import annotations

import asyncio
import json
import urllib.request

import pytest

from mas.config.loader import load_town
from mas.contracts.events import validate_event
from mas.models.router import ModelRouter
from mas.storage.store import TownStore
from mas.town.replay import verify
from mas.town.report import format_report, summarize
from mas.town.runtime import TownRuntime
from tests.helpers import CONFIGS

pytestmark = pytest.mark.llm
TOWN = CONFIGS / "towns" / "town-a-llm.yaml"
NEEDED = ("qwen2.5:3b-instruct", "nomic-embed-text")


def _ollama_models() -> set[str]:
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=2) as resp:
            data = json.load(resp)
    except OSError:
        return set()
    return {m["name"] for m in data.get("models", [])} | {
        m["name"].split(":")[0] for m in data.get("models", [])
    }


@pytest.fixture(scope="module", autouse=True)
def _server():
    models = _ollama_models()
    missing = [m for m in NEEDED if m not in models and m.split(":")[0] not in models]
    if not models or missing:
        pytest.skip(f"Ollama not reachable or models missing: {missing or 'server down'}")


def test_gate_ten_llm_agents_200_ticks(tmp_path):
    resolved = load_town(TOWN, root=CONFIGS)
    rt = TownRuntime.create(resolved, tmp_path / "live.sqlite")
    asyncio.run(rt.run(max_ticks=200, tick_ms=0))
    rt.close()
    store = TownStore(tmp_path / "live.sqlite", readonly=True)
    report = summarize(store)
    print("\n" + format_report(report))
    assert store.run().tick == 200 and store.run().run_state == "stopped"
    for env in store.events():
        validate_event(env)
    assert sum(report.decisions.values()) > 0
    stats = report.profiles["qwen-3b"]
    assert stats.succeeded > 0 and stats.prompt_tokens > 0 and max(stats.latency_ms) > 0
    assert all(m.get("digest") for m in report.models if m["profile_id"] == "qwen-3b")
    assert verify(store, resolved).ok
    store.close()


def test_traits_measurably_change_choices():
    from mas.agents.sensitivity import format_table, run_sensitivity

    resolved = load_town(
        CONFIGS / "towns" / "town-a.yaml",
        root=CONFIGS,
        sets={
            "population.agent_kind": "llm",
            "population.model_assignment": {"strategy": "single", "profile": "qwen-3b"},
        },
    )
    cfg = resolved.config

    async def go():
        router = ModelRouter(cfg.model_profiles)
        try:
            return await run_sensitivity(
                cfg, router, "qwen-3b", ["risk_tolerance", "extraversion", "agreeableness"], 6
            )
        finally:
            await router.aclose()

    report = asyncio.run(go())
    print("\n" + format_table(report))
    noise = sum(report.noise.values()) / len(report.noise)
    best = max(sum(row.values()) / len(row) for row in report.rows.values())
    assert best > noise, "no trait moved choices above the noise floor"
