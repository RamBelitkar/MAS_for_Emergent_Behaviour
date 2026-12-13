"""Trait rendering (README_AGENT_PERSONALITY §3).

Traits enter the prompt as data: a level word, the number and a short neutral description,
from one fixed table so the wording is identical for every agent. Nothing here names a group
outcome; ``tests/unit/agents/test_prompts.py`` checks that automatically.
"""

from __future__ import annotations

from mas.contracts.agent import Traits

PERSONALITY_VERSION = "personality-1"

# trait -> (description at the low end, description at the high end)
TRAIT_TEXT: dict[str, tuple[str, str]] = {
    "openness": (
        "prefers familiar routines, places and people",
        "curious about new places, ideas and people",
    ),
    "conscientiousness": ("acts on the moment and rarely plans", "plans ahead and keeps commitments"),
    "extraversion": ("enjoys time alone and talks little", "seeks company and conversation"),
    "agreeableness": (
        "puts own interests first and speaks bluntly",
        "values harmony and likes to help others",
    ),
    "neuroticism": ("stays calm under pressure", "worries and reacts strongly to threats"),
    "risk_tolerance": ("avoids uncertain gains", "comfortable with uncertain gains"),
    "time_preference": (
        "willing to wait for a larger reward later",
        "prefers a reward now over a larger one later",
    ),
    "honesty_prior": ("bends the truth when it is convenient", "values telling the truth"),
}


def level(value: float) -> str:
    if value < 0.2:
        return "very low"
    if value < 0.4:
        return "low"
    if value < 0.6:
        return "moderate"
    if value < 0.8:
        return "high"
    return "very high"


def render_traits(traits: Traits) -> str:
    lines = []
    for name, (low, high) in TRAIT_TEXT.items():
        value = getattr(traits, name)
        if value is None:
            continue
        lvl = level(value)
        if lvl in ("very low", "low"):
            text = low
        elif lvl in ("high", "very high"):
            text = high
        else:
            text = f"in between: sometimes {low}, sometimes {high}"
        lines.append(f"- {name.replace('_', ' ')}: {lvl} ({value:.2f}) - {text}")
    return "\n".join(lines) if lines else "- no notable traits"
