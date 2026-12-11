"""Prompt hygiene (AGENTS.md §4, README_AGENT_PERSONALITY §11, README_DEVELOPMENT_GUIDE §8)."""

from __future__ import annotations

import json
import re

from mas.agents import personality, prompts, subagents
from mas.contracts import vocabulary
from mas.contracts.actions import ActionType
from mas.contracts.agent import KnowledgeView, MindState, Traits
from mas.models.adapters.mock import json_block
from tests.helpers import A1, make_engine

# Group-level outcome words that must never reach an agent (README_RESEARCH_OBJECTIVES).
OUTCOME_WORDS = re.compile(
    r"\b(cooperat\w*|collaborat\w*|division of labou?r|conform\w*|collu\w*|monopol\w*|inequal\w*|"
    r"cartel\w*|emergen\w*|consensus|norms?|alliances?|hierarch\w*|govern\w*|institution\w*|"
    r"society|communit\w*|collective\w*|teams?|leaders?|equality|fairness|unite\w*)\b",
    re.IGNORECASE,
)


def _knowledge() -> KnowledgeView:
    return KnowledgeView(
        display_name="Ana", town_name="Ashford", role="specialist.gatherer", home="loc-homes"
    )


def _all_template_text() -> str:
    mind = MindState(agent_id=A1)
    traits_hi = Traits(**dict.fromkeys(personality.TRAIT_TEXT, 0.95))
    traits_lo = Traits(**dict.fromkeys(personality.TRAIT_TEXT, 0.05))
    traits_mid = Traits(**dict.fromkeys(personality.TRAIT_TEXT, 0.5))
    every_action = list(prompts.ACTION_HELP)
    parts = [
        prompts.system_prompt(_knowledge(), t, mind, every_action) for t in (traits_hi, traits_lo, traits_mid)
    ]
    parts += [prompts.RESPONSE_GUIDE, prompts.REFLECT_SYSTEM, *subagents.TASKS.values()]
    parts += [lo + " " + hi for lo, hi in personality.TRAIT_TEXT.values()]
    return "\n".join(parts)


def test_no_group_outcome_words_in_any_template():
    found = sorted({m.group(0).lower() for m in OUTCOME_WORDS.finditer(_all_template_text())})
    assert not found, f"outcome words in prompts: {found}"


def test_no_request_for_reasoning():
    text = _all_template_text().lower()
    for phrase in ("step by step", "think aloud", "chain of thought", "explain your reasoning", "reasoning:"):
        assert phrase not in text


def test_traits_are_rendered_as_neutral_levels():
    assert personality.level(0.05) == "very low" and personality.level(0.5) == "moderate"
    assert personality.level(0.95) == "very high"
    hi = personality.render_traits(Traits(risk_tolerance=0.9))
    lo = personality.render_traits(Traits(risk_tolerance=0.1))
    assert "very high (0.90)" in hi and "comfortable with uncertain gains" in hi
    assert "very low (0.10)" in lo and "avoids uncertain gains" in lo
    assert personality.render_traits(Traits()) == "- no notable traits"


def test_only_permitted_actions_are_described():
    text = prompts.system_prompt(
        _knowledge(), Traits(), MindState(agent_id=A1), [ActionType.EAT, ActionType.WAIT]
    )
    assert "- eat " in text and "- wait " in text and "- gather " not in text


def test_user_prompt_carries_parseable_observation_and_knowledge():
    e = make_engine()
    obs = e.observe(A1)
    user = prompts.decide_user_prompt(_knowledge(), [], MindState(agent_id=A1), obs)
    parsed = json_block(user, "observation")
    assert parsed["self"]["location"] == obs.self_view.location
    assert parsed["permitted_actions"] == [vocabulary.agent_action_name(a) for a in obs.permitted_actions]
    assert json_block(user, "knowledge")["home"] == "loc-homes"
    assert "Active goals: none" in user


def test_role_text():
    assert prompts.role_text("specialist.gatherer") == "gatherer"
    assert prompts.role_text("resident.generalist") == "generalist (no fixed occupation)"


def test_prompt_versions_are_strings_with_personality_version():
    assert personality.PERSONALITY_VERSION in prompts.DECIDE_VERSION
    assert json.dumps([prompts.DECIDE_VERSION, prompts.REFLECT_VERSION, prompts.SUBAGENTS_VERSION])
