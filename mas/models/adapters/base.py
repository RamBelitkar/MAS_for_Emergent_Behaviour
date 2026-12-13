"""Adapter interface and error classes (README_AGENT_MODEL_ROUTING §4)."""

from __future__ import annotations

import os
from typing import Protocol

import httpx

from mas.contracts.config.sections import ModelProfile
from mas.contracts.models import GenerateRequest, GenerateResult, ModelInfo


class AdapterError(Exception):
    def __init__(self, error_class: str, message: str) -> None:
        super().__init__(message)
        self.error_class = error_class


class TransportError(AdapterError):
    """Timeout, refused connection or server-side failure: worth retrying with backoff."""


class ProviderError(AdapterError):
    """The server answered but refused the request (unknown model, bad request): not retried."""


class ModelAdapter(Protocol):
    profile: ModelProfile

    async def generate(self, req: GenerateRequest) -> GenerateResult: ...

    async def embed(self, texts: list[str]) -> list[list[float]]: ...

    async def describe(self) -> ModelInfo: ...

    async def aclose(self) -> None: ...


class HttpAdapter:
    """Shared HTTP plumbing: one pooled client per profile, error mapping."""

    def __init__(self, profile: ModelProfile, transport: httpx.AsyncBaseTransport | None = None) -> None:
        if not profile.endpoint:
            raise ProviderError("config", f"profile {profile.id!r} needs an endpoint")
        self.profile = profile
        headers = {}
        if profile.api_key_env:
            key = os.environ.get(profile.api_key_env)
            if not key:
                raise ProviderError("config", f"environment variable {profile.api_key_env} is not set")
            headers["Authorization"] = f"Bearer {key}"
        self.client = httpx.AsyncClient(
            base_url=profile.endpoint.rstrip("/"),
            headers=headers,
            timeout=httpx.Timeout(profile.timeout_s, connect=min(5.0, profile.timeout_s)),
            transport=transport,
        )

    async def request(self, method: str, path: str, *, timeout: float | None = None, **kw: object) -> object:
        try:
            resp = await self.client.request(
                method,
                path,
                timeout=timeout if timeout is not None else httpx.USE_CLIENT_DEFAULT,
                **kw,  # type: ignore[arg-type]
            )
        except httpx.TimeoutException as exc:
            raise TransportError("timeout", f"{method} {path}: timed out") from exc
        except httpx.TransportError as exc:
            raise TransportError("connection", f"{method} {path}: {type(exc).__name__}") from exc
        if resp.status_code >= 500:
            raise TransportError(f"http_{resp.status_code}", f"{method} {path}: {resp.text[:200]}")
        if resp.status_code >= 400:
            raise ProviderError(f"http_{resp.status_code}", f"{method} {path}: {resp.text[:200]}")
        try:
            return resp.json()
        except ValueError as exc:
            raise ProviderError("bad_response", f"{method} {path}: response is not JSON") from exc

    async def aclose(self) -> None:
        await self.client.aclose()
