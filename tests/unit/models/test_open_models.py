"""Open-model catalogue, thinking handling and the setup script (README_OPEN_MODELS)."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from mas.contracts.config.sections import ModelProfile
from mas.contracts.models import ChatMessage, GenerateRequest
from mas.models import __main__ as cli
from mas.models.adapters import OllamaAdapter, OpenAICompatAdapter
from mas.models.schema import strip_thinking
from tests.helpers import CONFIGS

PROFILES = cli.load_profiles(CONFIGS)
FAMILIES = {"qwen3", "gemma3", "deepseek-r1", "phi4", "mistral"}


def _req():
    return GenerateRequest(messages=[ChatMessage(role="user", content="hi")], json_schema={"type": "object"})


def test_strip_thinking():
    assert strip_thinking('<think>I should eat.</think>\n{"a": 1}') == '{"a": 1}'
    assert strip_thinking('reasoning without opening tag</think>{"a": 1}') == '{"a": 1}'
    assert strip_thinking("<think>never closed") == ""
    assert strip_thinking('{"a": 1}') == '{"a": 1}'


def test_catalogue_has_the_open_families_with_metadata():
    decision = {p.id: p for p in PROFILES.values() if p.role == "decision" and p.provider != "mock"}
    assert {p.family for p in decision.values() if p.tier == "core"} == FAMILIES
    for pid, p in decision.items():
        assert p.provider == "ollama" and p.license and p.params_b and p.vram_gb, pid
        assert p.thinking in ("default", "off", "on"), pid  # YAML on/off must stay strings
    assert PROFILES["qwen3-4b"].thinking == "off" and PROFILES["deepseek-r1-8b"].thinking == "on"
    assert PROFILES["embed-nomic"].role == "embedding"
    for path in (CONFIGS / "model_profiles").glob("*.yaml"):
        assert path.stem in PROFILES


def test_no_paid_provider_exists():
    with pytest.raises(ValueError):
        ModelProfile(id="x", provider="anthropic", model="x")  # type: ignore[arg-type]


def test_ollama_thinking_switch_and_discarded_thinking():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "message": {"content": '<think>hmm</think>{"ok": true}', "thinking": "secret"},
                "eval_count": 9,
            },
        )

    for mode, expected in (("off", False), ("on", True)):
        p = PROFILES["qwen3-4b"].model_copy(update={"thinking": mode})
        res = asyncio.run(OllamaAdapter(p, httpx.MockTransport(handler)).generate(_req()))
        assert seen["body"]["think"] is expected and res.text == '{"ok": true}'
    p = PROFILES["mistral-7b"]
    asyncio.run(OllamaAdapter(p, httpx.MockTransport(handler)).generate(_req()))
    assert "think" not in seen["body"]  # models without a thinking mode get no switch


def test_openai_compat_thinking_switch():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "<think>x</think>{}"}}]})

    p = PROFILES["qwen3-8b"].model_copy(update={"provider": "openai_compat", "endpoint": "http://vllm.test"})
    res = asyncio.run(OpenAICompatAdapter(p, httpx.MockTransport(handler)).generate(_req()))
    assert seen["body"]["chat_template_kwargs"] == {"enable_thinking": False} and res.text == "{}"


def test_extra_profiles_are_listed_but_never_recommended():
    extra = {pid for pid, p in PROFILES.items() if p.tier == "extra"}
    assert {"qwen3.5-9b", "gpt-oss-20b", "olmo3-7b"} <= extra
    assert not extra & set(cli.recommended(PROFILES, 80))


def test_recommended_models_fit_the_gpu():
    small = cli.recommended(PROFILES, 6)
    assert "qwen3-4b" in small and "embed-nomic" in small
    assert all((PROFILES[p].vram_gb or 0) <= 6 for p in small)
    big = cli.recommended(PROFILES, 16)
    assert {"qwen3-14b", "phi4-14b", "deepseek-r1-14b", "gemma3-12b", "mistral-7b"} <= set(big)
    assert len([p for p in big if PROFILES[p].family == "qwen3"]) == 1  # one per family


def test_cli_list(capsys):
    assert cli.main(["--root", str(CONFIGS), "list", "--vram", "8"]) == 0
    out = capsys.readouterr().out
    assert "qwen3-4b" in out and "phi4-14b" in out and "recommended for this GPU" in out
    assert cli.main(["--root", str(CONFIGS), "pull", "nonexistent"]) == 2


def test_cli_pull_streams_progress(monkeypatch, capsys):
    lines = [
        {"status": "pulling manifest"},
        {"status": "downloading", "total": 100, "completed": 50},
        {"status": "success"},
    ]

    def handler(request):
        assert request.url.path == "/api/pull" and json.loads(request.content)["model"] == "qwen3:4b"
        return httpx.Response(200, content="\n".join(json.dumps(x) for x in lines).encode())

    real = httpx.AsyncClient
    monkeypatch.setattr(
        cli.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )
    assert cli.main(["--root", str(CONFIGS), "pull", "qwen3-4b"]) == 0
    out = capsys.readouterr().out
    assert "downloading 50%" in out and "success" in out
