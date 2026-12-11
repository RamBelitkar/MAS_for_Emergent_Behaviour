"""In-process mock provider (README_AGENT_MODEL_ROUTING §4): tests and GPU-free dry runs.

The default responder plays the part of a very simple model. It reads the JSON blocks the
prompt builder puts between ``<observation>``/``<knowledge>``/``<memories>`` tags and fills
whatever fields the requested JSON schema asks for. It is deterministic: the same prompt
always gives the same answer. Tests pass their own ``responder`` to script answers or to
inject invalid output. It is not a model of people and is never used for research runs.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from typing import Any

import numpy as np

from mas.contracts.config.sections import ModelProfile
from mas.contracts.models import GenerateRequest, GenerateResult, ModelInfo

Responder = Callable[[GenerateRequest], str]
EMBED_DIM = 64
_MEM_RE = re.compile(r"\bmem-[0-7][0-9A-HJKMNP-TV-Z]{25}\b")
_WORD_RE = re.compile(r"[a-z0-9]+")


def hashed_embedding(text: str, dim: int = EMBED_DIM) -> list[float]:
    """Deterministic bag-of-words vector (feature hashing), unit length. No model needed."""
    vec = np.zeros(dim, dtype=np.float64)
    for word in _WORD_RE.findall(text.lower()):
        h = int.from_bytes(hashlib.blake2b(word.encode(), digest_size=8).digest(), "little")
        vec[h % dim] += 1.0 if (h >> 32) & 1 else -1.0
    norm = float(np.linalg.norm(vec))
    return (vec / norm).tolist() if norm > 0 else vec.tolist()


def prompt_text(req: GenerateRequest) -> str:
    return "\n".join(m.content for m in req.messages)


def block(text: str, tag: str) -> str | None:
    """Content of the last ``<tag>…</tag>`` block in ``text``."""
    start = text.rfind(f"<{tag}>")
    end = text.rfind(f"</{tag}>")
    if start < 0 or end < start:
        return None
    return text[start + len(tag) + 2 : end].strip()


def json_block(text: str, tag: str) -> Any:
    raw = block(text, tag)
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def _act(action_type: str, params: dict[str, Any], why: str) -> dict[str, Any]:
    return {
        "type": "act",
        "action": {"action_type": action_type, "parameters": params, "intent_summary": why},
        "intent_summary": why,
    }


def _decide(obs: dict[str, Any], know: dict[str, Any], rng: np.random.Generator) -> dict[str, Any]:
    wait = {"type": "wait", "intent_summary": "Nothing to do right now."}
    permitted = set(obs.get("permitted_actions", []))
    me = obs.get("self", {})
    inv: dict[str, int] = me.get("inventory", {})
    needs: dict[str, float] = me.get("needs", {})
    loc = me.get("location")
    edible = [r for r in know.get("edible", ["food"]) if inv.get(r, 0) > 0]

    for t in obs.get("open_trades", []):
        if all(inv.get(r, 0) >= q for r, q in t.get("request", {}).items()) and "trade.accept" in permitted:
            return _act("trade.accept", {"tx_id": t["tx_id"]}, "Accept a trade I can afford.")
        if "trade.reject" in permitted:
            return _act("trade.reject", {"tx_id": t["tx_id"]}, "Decline a trade I cannot afford.")
    if needs.get("food", 0) > 0.5 and edible and "eat" in permitted:
        return _act("eat", {"resource": edible[0], "qty": 1}, "Eat something.")
    if needs.get("rest", 0) > 0.75 and "rest" in permitted:
        return _act("rest", {"ticks": 4}, "Rest for a while.")
    inbox = obs.get("inbox", [])
    if inbox and rng.random() < 0.4 and "communication.send" in permitted:
        m = inbox[0]
        return _act(
            "communication.send",
            {
                "channel": "direct",
                "recipients": [m["from"]],
                "text": "Thanks, noted.",
                "reply_to": m["message_id"],
            },
            "Answer a message.",
        )
    carried = sum(q for r, q in inv.items() if r != "coins")
    for r in obs.get("visible_resources", []):
        if r.get("level") != "empty" and "gather" in permitted and carried < 20:
            return _act("gather", {"node_id": r["node_id"], "resource": r["resource"], "qty": 2}, "Gather.")
    hungry = needs.get("food", 0) > 0.4
    targets = [
        n["location"]
        for n in know.get("known_nodes", [])
        if n.get("location") != loc and (not hungry or n.get("resource") in know.get("edible", ["food"]))
    ]
    if not targets:
        targets = [p["id"] for p in know.get("places", []) if p.get("id") != loc]
    if targets and "move" in permitted:
        return _act("move", {"to": targets[int(rng.integers(len(targets)))]}, "Go somewhere useful.")
    return wait


def default_responder(req: GenerateRequest) -> str:
    text = prompt_text(req)
    props = set((req.json_schema or {}).get("properties", {}))
    rng = np.random.default_rng(int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "little"))
    obs = json_block(text, "observation") or {}
    know = json_block(text, "knowledge") or {}
    mem_ids = _MEM_RE.findall(block(text, "memories") or "")
    out: dict[str, Any] = {}
    if "reflections" in props:
        out["reflections"] = (
            [{"insight": "Things change from day to day here.", "derived_from": mem_ids[:2]}]
            if mem_ids
            else []
        )
    if "situation_summary" in props:
        out["situation_summary"] = f"At {obs.get('self', {}).get('location', 'somewhere')}."
    if "belief_updates" in props:
        inbox = obs.get("inbox", [])
        out["belief_updates"] = (
            [
                {
                    "op": "upsert",
                    "proposition": f"{inbox[0]['from']} talks to me",
                    "confidence": 0.6,
                    "evidence_refs": [inbox[0]["message_id"]],
                }
            ]
            if inbox
            else []
        )
    if "goal_updates" in props:
        out["goal_updates"] = (
            [{"op": "create", "description": "Keep enough food", "priority": 0.6, "reason": "I get hungry"}]
            if "Active goals: none" in text
            else []
        )
    if "relationship_assessments" in props:
        out["relationship_assessments"] = []
    if "plan" in props:
        out["plan"] = {"steps": ["look after my needs", "gather what I can"]}
    if "decision" in props:
        out["decision"] = _decide(obs, know, rng)
    if "memory_candidates" in props:
        out["memory_candidates"] = [
            {
                "summary": f"Tick {obs.get('tick', 0)}: I was at {obs.get('self', {}).get('location', '?')}.",
                "type": "episodic",
                "importance_hint": 0.3,
            }
        ]
    return json.dumps(out)


class MockAdapter:
    def __init__(self, profile: ModelProfile, responder: Responder | None = None) -> None:
        self.profile = profile
        self.responder = responder or default_responder
        self.calls: list[GenerateRequest] = []

    async def generate(self, req: GenerateRequest) -> GenerateResult:
        self.calls.append(req)
        text = self.responder(req)
        return GenerateResult(
            text=text,
            prompt_tokens=sum(len(m.content) for m in req.messages) // 4,
            completion_tokens=len(text) // 4,
            latency_ms=0,
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [hashed_embedding(t) for t in texts]

    async def describe(self) -> ModelInfo:
        p = self.profile
        return ModelInfo(profile_id=p.id, provider=p.provider, model=p.model, digest="mock")

    async def aclose(self) -> None:
        return None
