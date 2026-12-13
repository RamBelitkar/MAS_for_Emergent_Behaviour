"""JSON-schema and JSON-text helpers shared by the adapters and the agents."""

from __future__ import annotations

import json
import re
from typing import Any

_THINK = re.compile(r"<think>.*?</think>", re.S)

_DROP = {"title"}


def inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Return ``schema`` with every ``$ref`` into ``$defs`` replaced by the definition.

    Local model servers (Ollama's grammar converter, llama.cpp) handle flat schemas more
    reliably than ``$ref`` chains. Titles are dropped to keep the schema short.
    """
    defs: dict[str, Any] = schema.get("$defs", {})

    def walk(node: Any, seen: tuple[str, ...]) -> Any:
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                name = ref.removeprefix("#/$defs/")
                if name in seen:
                    raise ValueError(f"recursive schema reference {name!r} cannot be inlined")
                rest = {k: v for k, v in node.items() if k != "$ref"}
                merged = {**walk(defs[name], (*seen, name)), **walk(rest, seen)}
                return merged
            return {k: walk(v, seen) for k, v in node.items() if k not in _DROP and k != "$defs"}
        if isinstance(node, list):
            return [walk(v, seen) for v in node]
        return node

    out = walk(schema, ())
    assert isinstance(out, dict)
    return out


def extract_json(text: str) -> Any:
    """Parse the JSON object in a model answer, tolerating code fences and text around it.

    Raises ``ValueError`` (``InvalidOutput`` in the router's terms) when there is none.
    """
    s = text.strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[1] if "\n" in s else s[3:]
        s = s.rsplit("```", 1)[0]
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        pass
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in the answer")
    try:
        return json.loads(s[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON: {exc.msg} at position {exc.pos}") from None


def strip_thinking(text: str) -> str:
    """Remove a reasoning model's thinking (``<think>…</think>``) from its answer.

    Thinking is chain-of-thought: it is never validated, stored or sent back to the model
    (AGENTS.md §4). An unclosed ``<think>`` leaves nothing usable; a lone ``</think>`` (some
    templates open the block in the prompt) keeps only what follows it.
    """
    out = _THINK.sub("", text)
    if "</think>" in out:
        out = out.rsplit("</think>", 1)[1]
    if "<think>" in out:
        out = out.split("<think>", 1)[0]
    return out.strip()
