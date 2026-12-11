"""OpenAI-compatible adapter: vLLM, llama.cpp server, LM Studio (``/v1/chat/completions``)."""

from __future__ import annotations

import time
from typing import Any

from mas.contracts.models import GenerateRequest, GenerateResult, ModelInfo
from mas.models.adapters.base import AdapterError, HttpAdapter, ProviderError
from mas.models.schema import strip_thinking


class OpenAICompatAdapter(HttpAdapter):
    async def generate(self, req: GenerateRequest) -> GenerateResult:
        body: dict[str, Any] = {
            "model": self.profile.model,
            "messages": [m.model_dump() for m in req.messages],
            "temperature": req.temperature,
            "top_p": req.top_p,
            "max_tokens": req.max_tokens,
        }
        if req.seed is not None:
            body["seed"] = req.seed
        if req.json_schema is not None and self.profile.structured_output == "json_schema":
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "response", "schema": req.json_schema},
            }
        if self.profile.thinking != "default":
            # vLLM / SGLang chat-template switch for Qwen3-style models; reasoning_content is dropped
            body["chat_template_kwargs"] = {"enable_thinking": self.profile.thinking == "on"}
        started = time.monotonic()
        data = await self.request("POST", "/v1/chat/completions", json=body, timeout=req.timeout_s)
        try:
            assert isinstance(data, dict)
            text = data["choices"][0]["message"]["content"]
            usage = data.get("usage") or {}
            assert isinstance(text, str)
        except (AssertionError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError("bad_response", "chat: no message content") from exc
        return GenerateResult(
            text=strip_thinking(text),
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            latency_ms=int((time.monotonic() - started) * 1000),
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        data = await self.request(
            "POST", "/v1/embeddings", json={"model": self.profile.model, "input": texts}
        )
        try:
            assert isinstance(data, dict)
            rows = sorted(data["data"], key=lambda r: r["index"])
            vectors = [[float(x) for x in r["embedding"]] for r in rows]
        except (AssertionError, KeyError, TypeError) as exc:
            raise ProviderError("bad_response", "embeddings: unexpected shape") from exc
        if len(vectors) != len(texts):
            raise ProviderError("bad_response", "embeddings: wrong number of vectors")
        return vectors

    async def describe(self) -> ModelInfo:
        p = self.profile
        info = ModelInfo(
            profile_id=p.id, provider=p.provider, model=p.model, endpoint=p.endpoint, digest=p.digest
        )
        try:
            data = await self.request("GET", "/v1/models")
            ids = [m.get("id") for m in data.get("data", [])] if isinstance(data, dict) else []
            if p.model not in ids:
                return info.model_copy(update={"available": False, "error": f"model {p.model!r} not served"})
            return info
        except AdapterError as exc:
            return info.model_copy(update={"available": False, "error": str(exc)[:300]})
