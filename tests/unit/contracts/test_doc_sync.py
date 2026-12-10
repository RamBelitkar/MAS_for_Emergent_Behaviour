"""Docs and contracts must agree (AGENTS.md §2, README_DEVELOPMENT_GUIDE §7).

* every ```json block in docs/ is annotated with ``<!-- contract: Name -->`` and validates;
* the event catalogue table equals ``EVENT_TYPES``;
* the action catalogue equals ``ActionType``; rejection reasons equal ``RejectionReason``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from mas.contracts.actions import ActionType, RejectionReason
from mas.contracts.agent import ModelResponse, ObservationPacket
from mas.contracts.events import EVENT_TYPES, EventEnvelope, validate_event
from mas.contracts.registry import CONTRACTS

DOCS = Path(__file__).resolve().parents[3] / "docs"
ORIGINALS = {"README_ARCHITECTURE_ELECTRON.md", "README_AGENT_ROLES_AND_WORKING.md"}
BLOCK = re.compile(r"(?:<!--\s*contract:\s*(\w+)\s*-->\n)?```json\n(.*?)^```", re.S | re.M)


def _doc_files() -> list[Path]:
    return sorted(p for p in DOCS.glob("**/*.md") if p.name not in ORIGINALS)


def _json_blocks() -> list[tuple[str, str | None, str]]:
    return [
        (f"{p.relative_to(DOCS)}#{i}", m.group(1), m.group(2))
        for p in _doc_files()
        for i, m in enumerate(BLOCK.finditer(p.read_text(encoding="utf-8")))
    ]


def _section(doc: str, start: str, end: str) -> str:
    text = (DOCS / doc).read_text(encoding="utf-8")
    return text[text.index(start) : text.index(end)]


def test_there_are_contract_examples():
    assert len(_json_blocks()) >= 6


@pytest.mark.parametrize(("where", "contract", "body"), _json_blocks(), ids=[b[0] for b in _json_blocks()])
def test_doc_json_examples_validate(where, contract, body):
    assert contract, f"{where}: json block needs a '<!-- contract: Name -->' line (or fence it as jsonc)"
    assert contract in CONTRACTS, f"{where}: unknown contract {contract!r}"
    data = json.loads(body)
    obj = CONTRACTS[contract].model_validate(data)
    if isinstance(obj, EventEnvelope):
        validate_event(obj)


def test_lifecycle_examples_are_consistent():
    """The response example cites only evidence present in the observation example."""
    blocks = {c: json.loads(b) for _, c, b in _json_blocks() if c in ("ObservationPacket", "ModelResponse")}
    obs = ObservationPacket.model_validate(blocks["ObservationPacket"])
    resp = ModelResponse.model_validate(blocks["ModelResponse"])
    assert resp.cited_evidence() <= obs.evidence_ids()
    assert resp.decision.action is not None
    assert resp.decision.action.action_type in obs.permitted_actions


EVENT_NAME = re.compile(r"`([a-z]+\.[a-z]+(?:_[a-z]+)*)`")


def test_event_catalogue_matches_doc():
    section = _section("04-network/README_EVENT_PROTOCOL.md", "## 5. Event catalogue", "## 6. Versioning")
    documented = set(EVENT_NAME.findall(section))
    only_doc, only_code = sorted(documented - set(EVENT_TYPES)), sorted(set(EVENT_TYPES) - documented)
    assert not only_doc and not only_code, f"only in doc: {only_doc}; only in code: {only_code}"


def _first_column_tokens(section: str) -> set[str]:
    tokens: set[str] = set()
    for line in section.splitlines():
        if line.startswith("| `"):
            tokens |= set(re.findall(r"`([a-z_.*]+)`", line.split("|")[1]))
    return tokens


def test_action_catalogue_matches_docs():
    engine = _first_column_tokens(
        _section("03-world/README_WORLD_ENGINE.md", "## 3. Action catalogue", "## 4.")
    )
    inst = _first_column_tokens(_section("03-world/README_INSTITUTIONS.md", "## 4. Building blocks", "## 5."))
    gov = _first_column_tokens(_section("03-world/README_GOVERNANCE.md", "## 4a. Actions", "## 5."))
    documented = (engine - {"institution.*", "governance.*"}) | inst | gov
    assert {"institution.*", "governance.*"} <= engine
    assert documented == {a.value for a in ActionType}


YAML_BLOCK = re.compile(r"^```yaml\n(.*?)^```", re.S | re.M)
FUTURE_SECTIONS = {"node_agent"}  # documented for M6; no contract yet


def _yaml_section_cases() -> list[tuple[str, str, object]]:
    import yaml

    cases = []
    for p in _doc_files():
        for i, m in enumerate(YAML_BLOCK.finditer(p.read_text(encoding="utf-8"))):
            try:
                data = yaml.safe_load(m.group(1))
            except yaml.YAMLError:
                continue  # shell snippets fenced as yaml are not config
            if isinstance(data, dict):
                cases += [(f"{p.relative_to(DOCS)}#{i}", k, v) for k, v in data.items()]
    return cases


def _section_validator(key: str):  # type: ignore[no-untyped-def]
    from pydantic import TypeAdapter

    from mas.contracts.config import ExperimentSection, ModelProfile, ObserverConfig, TownConfig

    if key in TownConfig.model_fields and key != "model_profiles":
        return TypeAdapter(TownConfig.model_fields[key].annotation)
    if key in ("model_profile",):
        return TypeAdapter(ModelProfile)
    if key == "model_profiles":
        return TypeAdapter(list[ModelProfile])
    if key == "experiment":
        return TypeAdapter(ExperimentSection)
    if key in ObserverConfig.model_fields:
        return TypeAdapter(ObserverConfig.model_fields[key].annotation)
    return None


@pytest.mark.parametrize(
    ("where", "key", "value"), _yaml_section_cases(), ids=[f"{w}:{k}" for w, k, _ in _yaml_section_cases()]
)
def test_doc_yaml_config_examples_validate(where, key, value):
    """Every config section shown in the docs is a real, valid section."""
    if key in FUTURE_SECTIONS:
        pytest.skip(f"{key} has no contract yet")
    validator = _section_validator(key)
    assert validator is not None, f"{where}: {key!r} is not a known config section"
    from pydantic import ValidationError

    try:
        validator.validate_python(value)
    except ValidationError as exc:  # docs show excerpts: missing required fields are fine, nothing else is
        real = [e for e in exc.errors() if e["type"] != "missing"]
        assert not real, f"{where}: {key}: {real}"


def test_rejection_reasons_match_doc():
    section = _section("03-world/README_WORLD_ENGINE.md", "## 4. Rejection reasons", "## 5.")
    documented = set(re.findall(r"`([a-z_]+)`", section))
    assert documented == {r.value for r in RejectionReason}
