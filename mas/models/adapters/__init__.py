"""Provider adapters. ``make_adapter`` picks one by ``ModelProfile.provider``."""

from __future__ import annotations

import httpx

from mas.contracts.config.sections import ModelProfile
from mas.models.adapters.base import AdapterError, ModelAdapter, ProviderError, TransportError
from mas.models.adapters.mock import MockAdapter
from mas.models.adapters.ollama import OllamaAdapter
from mas.models.adapters.openai_compat import OpenAICompatAdapter

__all__ = [
    "AdapterError",
    "MockAdapter",
    "ModelAdapter",
    "OllamaAdapter",
    "OpenAICompatAdapter",
    "ProviderError",
    "TransportError",
    "make_adapter",
]


def make_adapter(profile: ModelProfile, transport: httpx.AsyncBaseTransport | None = None) -> ModelAdapter:
    if profile.provider == "ollama":
        return OllamaAdapter(profile, transport)
    if profile.provider == "openai_compat":
        return OpenAICompatAdapter(profile, transport)
    if profile.provider == "mock":
        return MockAdapter(profile)
    raise ProviderError("not_implemented", f"provider {profile.provider!r} has no adapter yet")
