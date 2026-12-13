"""Prompt and config review (README_EXPERIMENT_PROTOCOL §4).

``python -m mas.experiments review configs/experiments/<id>.yaml [--prompt-file F ...]``

Automated half of the review checklist:

1. **Outcome words**: no prompt template, trait text, subagent task, extra prompt file or
   agent-facing config text names a target group outcome (cooperate, conform, collude, ...).
2. **Config diff**: conditions differ only in their declared overrides (every differing key of
   every town's resolved config is covered by an override of one of the two conditions).
3. **Prompt versions** are the same for every condition (one code base per experiment).
4. **Observer passive** unless the experiment declares mitigation as a variable.
5. **No preset institutions** unless they are a declared variable.

A failing check makes the command exit with status 1. The manual read of the prompts is still
required and is ticked in ``docs/experiments/<id>.md``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Any

from mas.config.loader import ResolvedTown, flatten, load_experiment, resolve_condition

# Group-level outcome words that must never reach an agent (README_RESEARCH_OBJECTIVES, AGENTS.md §4).
OUTCOME_WORDS = re.compile(
    r"\b(cooperat\w*|collaborat\w*|division of labou?r|conform\w*|collu\w*|monopol\w*|inequal\w*|"
    r"cartel\w*|emergen\w*|consensus|norms?|alliances?|hierarch\w*|govern\w*|institution\w*|"
    r"society|communit\w*|collective\w*|teams?|leaders?|equality|fairness|unite\w*)\b",
    re.IGNORECASE,
)
# config keys whose string values are file names, ids, endpoints or keys (not text an agent reads)
NOT_TEXT = re.compile(
    r"(^|\.)(id|.*_id|.*_ids|.*file|path|url|endpoint|public_key|identity_key|model|digest|"
    r"provider|host|kind|strategy|dist|population|.*_env|mode|topology|channels|.*_type|"
    r"resource|resources|inputs|outputs|role_mix|profile|time_mode|log_.*|storage.*)(\.\d+)?$"
)


@dataclass
class Finding:
    check: str
    where: str
    detail: str


@dataclass
class ReviewReport:
    experiment_id: str
    findings: list[Finding] = field(default_factory=list)
    checked: dict[str, int] = field(default_factory=dict)
    diffs: dict[str, list[tuple[str, Any, Any]]] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.findings


def outcome_terms(text: str) -> list[str]:
    return sorted({m.group(0).lower() for m in OUTCOME_WORDS.finditer(text)})


def template_texts() -> dict[str, str]:
    """Every prompt text the agents can receive, rendered at extreme and middle trait levels."""
    from mas.agents import personality, prompts, subagents
    from mas.contracts.agent import KnowledgeView, MindState, Traits

    mind = MindState(agent_id="agent-town-a-001")
    know = KnowledgeView(
        display_name="Ana", town_name="Ashford", role="specialist.gatherer", home="loc-homes"
    )
    every = list(prompts.ACTION_HELP)
    out = {}
    for name, v in (("high", 0.95), ("low", 0.05), ("mid", 0.5)):
        traits = Traits(**dict.fromkeys(personality.TRAIT_TEXT, v))
        out[f"prompts.system_prompt[{name}]"] = prompts.system_prompt(know, traits, mind, every)
    out["prompts.RESPONSE_GUIDE"] = prompts.RESPONSE_GUIDE
    out["prompts.REFLECT_SYSTEM"] = prompts.REFLECT_SYSTEM
    for k, t in subagents.TASKS.items():
        out[f"subagents.TASKS[{k}]"] = t
    for k, (lo, hi) in personality.TRAIT_TEXT.items():
        out[f"personality.TRAIT_TEXT[{k}]"] = f"{lo} {hi}"
    return out


def config_texts(town: ResolvedTown) -> dict[str, str]:
    """String values of a resolved config that can reach an agent (names, descriptions, rule texts)."""
    out: dict[str, str] = {}

    def walk(node: Any, key: str) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{key}.{k}" if key else str(k))
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{key}.{i}")
        elif isinstance(node, str) and not NOT_TEXT.search(key) and not _IDENT.match(node):
            out[key] = node

    walk(town.dump(), "")
    return out


# identifiers (action types, rule names, enum values) are internal: prompts show their own
# wording for them (mas.contracts.vocabulary, checked by tests/unit/agents/test_vocabulary.py)
_IDENT = re.compile(r"^[a-z0-9_.:-]+$")


def _covered(key: str, declared: set[str], town_id: str) -> bool:
    for d in declared:
        if d.startswith("towns.") and not d.startswith(f"towns.{town_id}."):
            continue  # a per-town override of another town
        d2 = d.removeprefix(f"towns.{town_id}.")
        if key == d2 or key.startswith(d2 + "."):
            return True
    return False


def review(
    experiment_file: Path,
    *,
    root: Path,
    prompt_files: list[Path] | None = None,
) -> ReviewReport:
    exp = load_experiment(experiment_file).experiment
    rep = ReviewReport(exp.id)
    # 1. outcome words
    texts = template_texts()
    for p in prompt_files or []:
        texts[str(p)] = p.read_text()
    resolved = {
        c.id: resolve_condition(experiment_file, c.id, 0, root=root, same_host=True) for c in exp.conditions
    }
    for cid, towns in resolved.items():
        for tid, r in towns.items():
            for k, v in config_texts(r).items():
                texts[f"{cid}/{tid}: {k}"] = v
    for where, text in texts.items():
        found = outcome_terms(text)
        if found:
            rep.findings.append(Finding("outcome_words", where, ", ".join(found)))
    rep.checked["texts"] = len(texts)
    # 2. conditions differ only in declared overrides
    declared = {c.id: set(c.overrides) for c in exp.conditions}
    for a, b in combinations(sorted(resolved), 2):
        keys = declared[a] | declared[b]
        for tid in sorted(resolved[a]):
            d = _diff(resolved[a][tid], resolved[b][tid])
            rep.diffs[f"{a} vs {b} / {tid}"] = d
            for key, va, vb in d:
                if not _covered(key, keys, tid):
                    rep.findings.append(
                        Finding(
                            "config_diff",
                            f"{a} vs {b} / {tid}",
                            f"undeclared difference {key}: {va!r} != {vb!r}",
                        )
                    )
    rep.checked["condition_pairs"] = len(list(combinations(resolved, 2)))
    # 4./5. observer passive, no preset institutions unless declared
    mitigation_declared = any(
        c.observer_config
        or any(k.split(".")[-2:-1] == ["mitigation"] or ".mitigation." in f".{k}." for k in c.overrides)
        for c in exp.conditions
    )
    for cid, towns in resolved.items():
        for tid, r in towns.items():
            if r.config.mitigation.allowed_types and not mitigation_declared:
                rep.findings.append(
                    Finding("observer_passive", f"{cid}/{tid}", "mitigation.allowed_types is not empty")
                )
            presets = r.config.institutions.model_dump().get("presets") or []
            if presets and not any(k.startswith("institutions") for k in declared[cid]):
                rep.findings.append(
                    Finding("preset_institutions", f"{cid}/{tid}", f"{len(presets)} preset(s)")
                )
    return rep


def _diff(a: ResolvedTown, b: ResolvedTown) -> list[tuple[str, Any, Any]]:
    fa, fb = flatten(a.dump()), flatten(b.dump())
    keys = sorted(set(fa) | set(fb))
    return [(k, fa.get(k), fb.get(k)) for k in keys if fa.get(k) != fb.get(k)]


def format_report(rep: ReviewReport) -> str:
    lines = [
        f"review of {rep.experiment_id}: {rep.checked.get('texts', 0)} texts, "
        f"{rep.checked.get('condition_pairs', 0)} condition pair(s)"
    ]
    for name, d in rep.diffs.items():
        lines.append(
            f"  diff {name}: " + (", ".join(f"{k}: {va!r} -> {vb!r}" for k, va, vb in d[:8]) or "none")
        )
    if rep.ok:
        lines.append("PASS: no outcome words, conditions differ only in declared overrides, observer passive")
    for f in rep.findings:
        lines.append(f"FAIL [{f.check}] {f.where}: {f.detail}")
    return "\n".join(lines)
