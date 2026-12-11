"""Model router (README_AGENT_MODEL_ROUTING §6-9).

Per-profile and per-endpoint semaphores, validation retries with the error appended,
transport retries with exponential backoff, optional fallback profile, and a telemetry record
for every attempt. The router does not write events: callers turn :class:`CallRecord` objects
into ``model.call_completed`` events.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Generic, TypeVar

from mas.contracts.config.sections import ModelProfile
from mas.contracts.models import CallRecord, ChatMessage, GenerateRequest, ModelInfo
from mas.models.adapters import AdapterError, ModelAdapter, ProviderError, TransportError, make_adapter

T = TypeVar("T")
AdapterFactory = Callable[[ModelProfile], ModelAdapter]
Sleep = Callable[[float], Awaitable[None]]


RETRY_INSTRUCTION = "Reply again with one JSON object only."


class InvalidOutput(ValueError):
    """Raised by a validator when a model answer cannot be used; the message goes back to the model."""


@dataclass
class InvalidAttempt:
    attempt: int
    error: str
    raw_output_hash: str


@dataclass
class Routed(Generic[T]):
    value: T | None = None
    records: list[CallRecord] = field(default_factory=list)
    invalid: list[InvalidAttempt] = field(default_factory=list)
    unavailable: bool = False  # transport failures exhausted the retries
    error: str | None = None


def output_hash(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


class ModelRouter:
    def __init__(
        self,
        profiles: Mapping[str, ModelProfile],
        adapter_factory: AdapterFactory | None = None,
        sleep: Sleep = asyncio.sleep,
        backoff_base_s: float = 1.0,
    ) -> None:
        self.profiles = dict(profiles)
        self._factory = adapter_factory or make_adapter
        self._adapters: dict[str, ModelAdapter] = {}
        self._profile_sem: dict[str, asyncio.Semaphore] = {}
        self._endpoint_sem: dict[str, asyncio.Semaphore] = {}
        self._sleep = sleep
        self._backoff = backoff_base_s
        self.info: dict[str, ModelInfo] = {}

    # ------------------------------------------------------------------ plumbing
    def adapter(self, profile_id: str) -> ModelAdapter:
        if profile_id not in self._adapters:
            self._adapters[profile_id] = self._factory(self.profiles[profile_id])
        return self._adapters[profile_id]

    def _sems(self, p: ModelProfile) -> tuple[asyncio.Semaphore, asyncio.Semaphore | None]:
        ps = self._profile_sem.setdefault(p.id, asyncio.Semaphore(p.max_concurrency))
        es = None
        if p.endpoint and p.endpoint_max_concurrency:
            es = self._endpoint_sem.setdefault(p.endpoint, asyncio.Semaphore(p.endpoint_max_concurrency))
        return ps, es

    def _record(self, p: ModelProfile, purpose: str, **kw: object) -> CallRecord:
        digest = self.info[p.id].digest if p.id in self.info else p.digest
        return CallRecord(
            profile_id=p.id,
            provider=p.provider,
            model=p.model,
            digest=digest,
            purpose=purpose,
            **kw,  # type: ignore[arg-type]
        )

    async def describe(self, profile_ids: list[str]) -> list[ModelInfo]:
        out = []
        for pid in sorted(set(profile_ids)):
            p = self.profiles[pid]
            try:
                info = await self.adapter(pid).describe()
            except AdapterError as exc:
                info = ModelInfo(
                    profile_id=pid, provider=p.provider, model=p.model, available=False, error=str(exc)[:300]
                )
            self.info[pid] = info
            out.append(info)
        return out

    async def aclose(self) -> None:
        for a in self._adapters.values():
            await a.aclose()
        self._adapters.clear()

    # ------------------------------------------------------------------ generation
    async def generate(
        self,
        profile_id: str,
        req: GenerateRequest,
        validate: Callable[[str], T],
        *,
        purpose: str,
        validation_retries: int,
    ) -> Routed[T]:
        """Call the model until ``validate`` accepts an answer or the retries run out.

        ``validate`` raises :class:`InvalidOutput` (or ``ValueError``) for unusable answers;
        the next attempt carries the error message so the model can correct itself (§7).
        """
        out: Routed[T] = Routed()
        await self._generate_on(profile_id, req, validate, purpose, validation_retries, out)
        p = self.profiles[profile_id]
        if out.unavailable and p.fallback_profile and p.fallback_profile in self.profiles:
            out.unavailable = False
            await self._generate_on(p.fallback_profile, req, validate, purpose, validation_retries, out)
        return out

    async def _generate_on(
        self,
        profile_id: str,
        req: GenerateRequest,
        validate: Callable[[str], T],
        purpose: str,
        validation_retries: int,
        out: Routed[T],
    ) -> None:
        p = self.profiles[profile_id]
        adapter = self.adapter(profile_id)
        messages = list(req.messages)
        attempt = transport_failures = invalid = 0
        while True:
            attempt += 1
            queued = time.monotonic()
            ps, es = self._sems(p)
            async with ps:
                if es is not None:
                    await es.acquire()
                wait_ms = int((time.monotonic() - queued) * 1000)
                try:
                    result = await adapter.generate(req.model_copy(update={"messages": messages}))
                except TransportError as exc:
                    out.records.append(
                        self._record(
                            p,
                            purpose,
                            attempt=attempt,
                            queue_wait_ms=wait_ms,
                            success=False,
                            error_class=exc.error_class,
                        )
                    )
                    transport_failures += 1
                    if transport_failures > p.retries:
                        out.unavailable = True
                        out.error = str(exc)[:300]
                        return
                    delay = self._backoff * 2 ** (transport_failures - 1)
                    result = None
                except ProviderError as exc:
                    out.records.append(
                        self._record(
                            p,
                            purpose,
                            attempt=attempt,
                            queue_wait_ms=wait_ms,
                            success=False,
                            error_class=exc.error_class,
                        )
                    )
                    out.error = str(exc)[:300]
                    return
                finally:
                    if es is not None:
                        es.release()
            if result is None:
                await self._sleep(delay)
                continue
            out.records.append(
                self._record(
                    p,
                    purpose,
                    attempt=attempt,
                    queue_wait_ms=wait_ms,
                    prompt_tokens=result.prompt_tokens,
                    completion_tokens=result.completion_tokens,
                    latency_ms=result.latency_ms,
                    success=True,
                )
            )
            try:
                out.value = validate(result.text)
                return
            except ValueError as exc:
                invalid += 1
                error = str(exc)[:480]
                out.invalid.append(InvalidAttempt(attempt, error, output_hash(result.text)))
                if invalid > validation_retries:
                    out.error = f"invalid output after {invalid} attempts"
                    return
                messages = [
                    *messages,
                    ChatMessage(role="assistant", content=result.text[:4000]),
                    ChatMessage(
                        role="user",
                        content=f"That answer could not be used: {error}\n" + RETRY_INSTRUCTION,
                    ),
                ]

    async def embed(
        self, profile_id: str, texts: list[str], *, purpose: str = "embedding"
    ) -> tuple[list[list[float]] | None, list[CallRecord]]:
        p = self.profiles[profile_id]
        ps, es = self._sems(p)
        queued = time.monotonic()
        async with ps:
            if es is not None:
                await es.acquire()
            wait_ms = int((time.monotonic() - queued) * 1000)
            started = time.monotonic()
            try:
                vectors = await self.adapter(profile_id).embed(texts)
            except AdapterError as exc:
                return None, [
                    self._record(
                        p, purpose, queue_wait_ms=wait_ms, success=False, error_class=exc.error_class
                    )
                ]
            finally:
                if es is not None:
                    es.release()
        latency = int((time.monotonic() - started) * 1000)
        tokens = sum(len(t) for t in texts) // 4
        return vectors, [
            self._record(
                p, purpose, queue_wait_ms=wait_ms, prompt_tokens=tokens, latency_ms=latency, success=True
            )
        ]
