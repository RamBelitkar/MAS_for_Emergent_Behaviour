"""Ollama adapter: ``/api/chat``, ``/api/embed``, ``/api/tags``, ``/api/show``, ``/api/version``."""

from __future__ import annotations

import time
from typing import Any

from mas.contracts.models import GenerateRequest, GenerateResult, ModelInfo
from mas.models.adapters.base import AdapterError, HttpAdapter, ProviderError
from mas.models.schema import strip_thinking


def _as_dict(obj: object, what: str) -> dict[str, Any]:
    if not isinstance(obj, dict):
        raise ProviderError("bad_response", f"{what}: expected a JSON object")
    return obj


class OllamaAdapter(HttpAdapter):
    async def generate(self, req: GenerateRequest) -> GenerateResult:
        options: dict[str, Any] = {
            "temperature": req.temperature,
            "top_p": req.top_p,
            "num_predict": req.max_tokens,
        }
        if req.seed is not None:
            options["seed"] = req.seed
        if req.context_window:
            options["num_ctx"] = req.context_window
        body: dict[str, Any] = {
            "model": self.profile.model,
            "messages": [m.model_dump() for m in req.messages],
            "stream": False,
            "options": options,
        }
        if req.json_schema is not None and self.profile.structured_output != "none":
            body["format"] = req.json_schema
        if self.profile.thinking != "default":
            body["think"] = self.profile.thinking == "on"  # Ollama returns thinking separately; dropped
        started = time.monotonic()
        data = _as_dict(await self.request("POST", "/api/chat", json=body, timeout=req.timeout_s), "chat")
        message = data.get("message")
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            raise ProviderError("bad_response", "chat: no message content")
        return GenerateResult(
            text=strip_thinking(message["content"]),
            prompt_tokens=int(data.get("prompt_eval_count") or 0),
            completion_tokens=int(data.get("eval_count") or 0),
            latency_ms=int((time.monotonic() - started) * 1000),
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        data = _as_dict(
            await self.request("POST", "/api/embed", json={"model": self.profile.model, "input": texts}),
            "embed",
        )
        vectors = data.get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise ProviderError("bad_response", "embed: wrong number of embeddings")
        return [[float(x) for x in v] for v in vectors]

    async def describe(self) -> ModelInfo:
        p = self.profile
        info = ModelInfo(profile_id=p.id, provider=p.provider, model=p.model, endpoint=p.endpoint)
        try:
            version = _as_dict(await self.request("GET", "/api/version"), "version").get("version")
            tags = _as_dict(await self.request("GET", "/api/tags"), "tags").get("models", [])
            entry = next(
                (m for m in tags if isinstance(m, dict) and p.model in (m.get("name"), m.get("model"))), None
            )
            if entry is None:
                return info.model_copy(
                    update={
                        "server_version": version,
                        "available": False,
                        "error": f"model {p.model!r} is not pulled on this server",
                    }
                )
            show = _as_dict(await self.request("POST", "/api/show", json={"model": p.model}), "show")
            details = show.get("details") or {}
            model_info = show.get("model_info") or {}
            ctx = next((v for k, v in model_info.items() if k.endswith(".context_length")), None)
            return info.model_copy(
                update={
                    "server_version": version,
                    "digest": entry.get("digest") or p.digest,
                    "quantization": details.get("quantization_level"),
                    "context_length": int(ctx) if isinstance(ctx, int) and ctx > 0 else None,
                }
            )
        except AdapterError as exc:
            return info.model_copy(update={"available": False, "error": str(exc)[:300]})
