"""Model layer (README_AGENT_MODEL_ROUTING §4, §6-9, §12)."""

from __future__ import annotations

import asyncio
import json
import socket

import httpx
import pytest

from mas.contracts.config.sections import ModelProfile
from mas.contracts.models import ChatMessage, GenerateRequest, GenerateResult, ModelInfo
from mas.models.adapters import MockAdapter, OllamaAdapter, OpenAICompatAdapter, ProviderError, TransportError
from mas.models.router import InvalidOutput, ModelRouter
from mas.models.schema import extract_json, inline_refs


def _profile(**kw):
    base = {"id": "p1", "provider": "ollama", "endpoint": "http://model.test", "model": "m:1", "retries": 2}
    return ModelProfile(**{**base, **kw})


def _req(**kw):
    return GenerateRequest(messages=[ChatMessage(role="user", content="hi")], **kw)


def test_extract_json_tolerates_fences_and_text():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Sure! {"a": {"b": 2}} hope that helps') == {"a": {"b": 2}}
    with pytest.raises(ValueError):
        extract_json("no json here")
    with pytest.raises(ValueError):
        extract_json('{"a": }')


def test_inline_refs_removes_defs():
    from mas.contracts.actions import ActionType
    from mas.contracts.agent import response_model_for

    schema = inline_refs(response_model_for([ActionType.WAIT, ActionType.EAT]).model_json_schema())
    text = json.dumps(schema)
    assert "$ref" not in text and "$defs" not in text
    assert set(schema["properties"]) >= {"decision", "belief_updates", "memory_candidates"}


# ---------------------------------------------------------------- ollama
def test_ollama_generate_sends_schema_and_options_and_reads_tokens():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200, json={"message": {"content": '{"x": 1}'}, "prompt_eval_count": 120, "eval_count": 30}
        )

    adapter = OllamaAdapter(_profile(), httpx.MockTransport(handler))
    res = asyncio.run(
        adapter.generate(_req(json_schema={"type": "object"}, seed=7, max_tokens=50, context_window=4096))
    )
    assert seen["path"] == "/api/chat"
    body = seen["body"]
    assert body["format"] == {"type": "object"} and body["stream"] is False
    assert body["options"] == {
        "temperature": 0.7,
        "top_p": 0.9,
        "num_predict": 50,
        "seed": 7,
        "num_ctx": 4096,
    }
    assert (res.text, res.prompt_tokens, res.completion_tokens) == ('{"x": 1}', 120, 30)


def test_ollama_describe_records_digest_and_context():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.9.1"})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "m:1", "digest": "sha256:abc"}]})
        if request.url.path == "/api/show":
            return httpx.Response(
                200,
                json={
                    "details": {"quantization_level": "Q4_K_M"},
                    "model_info": {"qwen2.context_length": 32768},
                },
            )
        return httpx.Response(404)

    info = asyncio.run(OllamaAdapter(_profile(), httpx.MockTransport(handler)).describe())
    assert (info.digest, info.quantization, info.context_length, info.server_version) == (
        "sha256:abc",
        "Q4_K_M",
        32768,
        "0.9.1",
    )
    assert info.available


def test_ollama_describe_flags_missing_model():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.9.1"})
        return httpx.Response(200, json={"models": [{"name": "other:1"}]})

    info = asyncio.run(OllamaAdapter(_profile(), httpx.MockTransport(handler)).describe())
    assert not info.available and "not pulled" in (info.error or "")


def test_ollama_errors_are_classified():
    def server_error(request):
        return httpx.Response(503, text="loading")

    def not_found(request):
        return httpx.Response(404, text="model not found")

    with pytest.raises(TransportError) as e5:
        asyncio.run(OllamaAdapter(_profile(), httpx.MockTransport(server_error)).generate(_req()))
    assert e5.value.error_class == "http_503"
    with pytest.raises(ProviderError):
        asyncio.run(OllamaAdapter(_profile(), httpx.MockTransport(not_found)).generate(_req()))


def test_refused_connection_is_a_transport_error():
    with socket.socket() as s:  # a port nobody listens on
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    adapter = OllamaAdapter(_profile(endpoint=f"http://127.0.0.1:{port}", timeout_s=2))
    with pytest.raises(TransportError) as exc:
        asyncio.run(adapter.generate(_req()))
    assert exc.value.error_class == "connection"


def test_openai_compat_uses_response_format_and_usage():
    seen = {}

    def handler(request):
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "{}"}}],
                "usage": {"prompt_tokens": 9, "completion_tokens": 2},
            },
        )

    p = _profile(provider="openai_compat")
    res = asyncio.run(
        OpenAICompatAdapter(p, httpx.MockTransport(handler)).generate(_req(json_schema={"type": "object"}))
    )
    assert seen["path"] == "/v1/chat/completions"
    assert seen["body"]["response_format"]["json_schema"]["schema"] == {"type": "object"}
    assert (res.prompt_tokens, res.completion_tokens) == (9, 2)


def test_api_key_comes_from_environment(monkeypatch):
    p = _profile(provider="openai_compat", api_key_env="MAS_TEST_KEY")
    with pytest.raises(ProviderError):
        OpenAICompatAdapter(p)
    monkeypatch.setenv("MAS_TEST_KEY", "secret")
    assert OpenAICompatAdapter(p).client.headers["Authorization"] == "Bearer secret"


# ---------------------------------------------------------------- router
class Scripted:
    """Adapter double: answers from a list; strings are outputs, exceptions are raised."""

    def __init__(self, profile, answers, delay=0.0):
        self.profile = profile
        self.answers = list(answers)
        self.requests: list[GenerateRequest] = []
        self.delay = delay
        self.active = 0
        self.peak = 0

    async def generate(self, req):
        self.requests.append(req)
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            a = self.answers.pop(0) if self.answers else "{}"
            if isinstance(a, Exception):
                raise a
            return GenerateResult(text=a, prompt_tokens=10, completion_tokens=5, latency_ms=3)
        finally:
            self.active -= 1

    async def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]

    async def describe(self):
        return ModelInfo(profile_id=self.profile.id, provider="ollama", model=self.profile.model, digest="d1")

    async def aclose(self):
        pass


def _router(answers, sleeps=None, **profile_kw):
    profiles = {"p1": _profile(**profile_kw), "p2": _profile(id="p2", model="m:2")}
    adapters = {}

    def factory(p):
        adapters[p.id] = Scripted(p, answers.get(p.id, []) if isinstance(answers, dict) else answers)
        return adapters[p.id]

    async def fake_sleep(s):
        if sleeps is not None:
            sleeps.append(s)

    return ModelRouter(profiles, factory, sleep=fake_sleep), adapters


def _int_validator(text):
    data = extract_json(text)
    if not isinstance(data.get("n"), int):
        raise InvalidOutput("n must be an integer")
    return data["n"]


def test_router_retries_invalid_output_with_the_error_appended():
    router, adapters = _router(['{"n": "x"}', '{"n": 4}'])
    out = asyncio.run(router.generate("p1", _req(), _int_validator, purpose="decision", validation_retries=2))
    assert out.value == 4
    assert [i.attempt for i in out.invalid] == [1]
    assert out.invalid[0].raw_output_hash.startswith("sha256:")
    second = adapters["p1"].requests[1].messages
    assert second[-2].role == "assistant" and "n must be an integer" in second[-1].content
    assert [r.success for r in out.records] == [True, True] and [r.attempt for r in out.records] == [1, 2]
    assert out.records[0].prompt_tokens == 10 and out.records[0].purpose == "decision"


def test_router_gives_up_after_validation_retries():
    router, _ = _router(["garbage", "garbage", "garbage", '{"n": 1}'])
    out = asyncio.run(router.generate("p1", _req(), _int_validator, purpose="decision", validation_retries=2))
    assert out.value is None and len(out.invalid) == 3 and not out.unavailable


def test_router_backs_off_on_transport_errors_then_reports_unavailable():
    sleeps: list[float] = []
    err = TransportError("connection", "refused")
    router, _ = _router([err, err, err], sleeps)
    out = asyncio.run(router.generate("p1", _req(), _int_validator, purpose="decision", validation_retries=2))
    assert out.unavailable and out.value is None
    assert sleeps == [1.0, 2.0]  # exponential backoff between the retries
    assert [r.error_class for r in out.records] == ["connection"] * 3


def test_router_recovers_after_a_transient_error():
    router, _ = _router([TransportError("timeout", "slow"), '{"n": 2}'], [])
    out = asyncio.run(router.generate("p1", _req(), _int_validator, purpose="decision", validation_retries=0))
    assert out.value == 2 and [r.success for r in out.records] == [False, True]


def test_router_uses_fallback_profile_only_when_configured():
    err = TransportError("connection", "refused")
    router, _ = _router({"p1": [err], "p2": ['{"n": 9}']}, [], retries=0, fallback_profile="p2")
    out = asyncio.run(router.generate("p1", _req(), _int_validator, purpose="decision", validation_retries=0))
    assert out.value == 9 and [r.profile_id for r in out.records] == ["p1", "p2"]


def test_router_provider_error_is_not_retried():
    router, adapters = _router([ProviderError("http_404", "no model"), '{"n": 1}'])
    out = asyncio.run(router.generate("p1", _req(), _int_validator, purpose="decision", validation_retries=2))
    assert out.value is None and out.error and len(adapters["p1"].requests) == 1


def test_router_respects_max_concurrency():
    router, _adapters = _router(['{"n": 1}'] * 8, max_concurrency=2)
    adapters_holder = router.adapter("p1")
    adapters_holder.delay = 0.01

    async def go():
        await asyncio.gather(
            *(
                router.generate("p1", _req(), _int_validator, purpose="decision", validation_retries=0)
                for _ in range(8)
            )
        )

    asyncio.run(go())
    assert adapters_holder.peak == 2


def test_router_describe_and_digest_in_records():
    router, _ = _router(['{"n": 1}'])

    async def go():
        infos = await router.describe(["p1"])
        out = await router.generate("p1", _req(), _int_validator, purpose="decision", validation_retries=0)
        return infos, out

    infos, out = asyncio.run(go())
    assert infos[0].digest == "d1" and out.records[0].digest == "d1"


def test_mock_adapter_default_responder_is_deterministic_and_valid_json():
    p = ModelProfile(id="mock", provider="mock", model="mock-v1")
    a = MockAdapter(p)
    req = _req(json_schema={"properties": {"decision": {}, "memory_candidates": {}}})
    one = asyncio.run(a.generate(req)).text
    assert one == asyncio.run(a.generate(req)).text
    assert set(json.loads(one)) == {"decision", "memory_candidates"}
