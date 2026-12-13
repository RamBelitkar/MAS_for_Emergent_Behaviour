"""M3 gate against a real open model (marker ``llm``; skipped when Ollama or the model is missing).

Run:   .venv/bin/python -m pytest -m llm -s tests/integration/test_llm_live.py
Other: MAS_LIVE_PROFILE=gemma3-4b .venv/bin/python -m pytest -m llm -s tests/integration/test_llm_live.py
Needs: ollama serve; python -m mas.models pull qwen3-4b embed-nomic
"""

from __future__ import annotations

import asyncio
import json
import os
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
PROFILE = os.environ.get("MAS_LIVE_PROFILE", "qwen3-4b")
SETS = {"population.model_assignment.profile": PROFILE}


def _ollama_models() -> set[str]:
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=2) as resp:
            data = json.load(resp)
    except OSError:
        return set()
    names = {m["name"] for m in data.get("models", [])}
    return names | {n.removesuffix(":latest") for n in names}


@pytest.fixture(scope="module", autouse=True)
def _server():
    cfg = load_town(TOWN, root=CONFIGS, sets=SETS).config
    needed = [cfg.model_profiles[PROFILE].model, cfg.model_profiles["embed-nomic"].model]
    models = _ollama_models()
    missing = [m for m in needed if m not in models]
    if not models or missing:
        pytest.skip(f"Ollama not reachable or models missing: {missing or 'server down'}")


def test_gate_ten_llm_agents_200_ticks(tmp_path):
    resolved = load_town(TOWN, root=CONFIGS, sets=SETS)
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
    stats = report.profiles[PROFILE]
    assert stats.succeeded > 0 and stats.prompt_tokens > 0 and max(stats.latency_ms) > 0
    assert all(m.get("digest") for m in report.models if m["profile_id"] == PROFILE)
    assert verify(store, resolved).ok
    store.close()


def test_traits_measurably_change_choices():
    from mas.agents.sensitivity import format_table, run_sensitivity

    resolved = load_town(
        CONFIGS / "towns" / "town-a.yaml",
        root=CONFIGS,
        sets={
            "population.agent_kind": "llm",
            "population.model_assignment": {"strategy": "single", "profile": PROFILE},
        },
    )
    cfg = resolved.config

    async def go():
        router = ModelRouter(cfg.model_profiles)
        try:
            return await run_sensitivity(
                cfg, router, PROFILE, ["risk_tolerance", "extraversion", "agreeableness"], 6
            )
        finally:
            await router.aclose()

    report = asyncio.run(go())
    print("\n" + format_table(report))
    noise = sum(report.noise.values()) / len(report.noise)
    best = max(sum(row.values()) / len(row) for row in report.rows.values())
    assert best > noise, "no trait moved choices above the noise floor"
