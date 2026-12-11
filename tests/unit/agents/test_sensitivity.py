"""Trait sensitivity script (README_AGENT_PERSONALITY §7, §11)."""

from __future__ import annotations

import asyncio
import json

from mas.agents.sensitivity import format_table, main, run_sensitivity, situations, tvd
from mas.models.adapters import MockAdapter
from mas.models.adapters.mock import json_block, prompt_text
from mas.models.router import ModelRouter
from tests.helpers import resolved


def planted(req):
    """A stand-in model whose choices depend on one trait line only: bold agents accept offers."""
    obs = json_block(prompt_text(req), "observation")
    if "risk tolerance: very high" in req.messages[0].content and obs.get("open_trades"):
        tx = obs["open_trades"][0]["tx_id"]
        action = {"action_type": "trade.accept", "parameters": {"tx_id": tx}}
        return json.dumps({"decision": {"type": "act", "intent_summary": "accept", "action": action}})
    return json.dumps({"decision": {"type": "wait", "intent_summary": "wait"}})


def test_tvd():
    from collections import Counter

    assert tvd(Counter(a=2), Counter(a=5)) == 0.0
    assert tvd(Counter(a=2), Counter(b=2)) == 1.0
    assert tvd(Counter(a=1, b=1), Counter(a=2)) == 0.5


def test_situations_are_valid_and_neutral():
    from tests.unit.agents.test_prompts import OUTCOME_WORDS

    for name, obs in situations().items():
        assert obs.permitted_actions, name
        assert not OUTCOME_WORDS.search(obs.model_dump_json()), name


def test_planted_trait_effect_is_detected_and_others_stay_at_the_floor():
    cfg = resolved(**{"population.agent_kind": "llm"}).config
    router = ModelRouter(cfg.model_profiles, lambda p: MockAdapter(p, planted))
    report = asyncio.run(run_sensitivity(cfg, router, "mock", ["risk_tolerance", "openness"], repeats=2))
    assert report.rows["risk_tolerance"]["offer_from_stranger"] == 1.0
    assert all(v == 0.0 for v in report.rows["openness"].values())
    assert all(v == 0.0 for v in report.noise.values())
    table = format_table(report)
    assert "risk_tolerance" in table and "noise floor" in table


def test_cli_runs_with_the_mock_profile(capsys):
    assert main(["--profile", "mock", "--repeats", "1", "--traits", "openness"]) == 0
    assert "openness" in capsys.readouterr().out
    assert main(["--profile", "mock", "--traits", "charisma"]) == 2
