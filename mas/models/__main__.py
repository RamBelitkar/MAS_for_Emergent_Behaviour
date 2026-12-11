"""``python -m mas.models`` — set up and check the open models (README_OPEN_MODELS).

python -m mas.models list                          # catalogue; marks what fits this GPU
python -m mas.models list --vram 12                # ... for a GPU with 12 GB
python -m mas.models pull qwen3-4b embed-nomic     # download through the Ollama server
python -m mas.models pull --recommended            # largest fitting model per family + embeddings
python -m mas.models check qwen3-4b                # structured-output test call: latency, digest

Talks to Ollama over its HTTP API (``endpoint`` in each profile), so it works the same on
Linux and Windows town PCs. Profiles for ``openai_compat`` servers (vLLM, llama.cpp) are
served by those servers; ``pull`` skips them.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx
import yaml
from pydantic import BaseModel, ValidationError

from mas.contracts.config.sections import ModelProfile
from mas.contracts.models import ChatMessage, GenerateRequest
from mas.models.adapters import AdapterError, make_adapter
from mas.models.schema import extract_json, inline_refs

HEADROOM_GB = 0.5  # left free for the embedding model and the desktop


def load_profiles(root: Path) -> dict[str, ModelProfile]:
    out = {}
    for path in sorted((root / "model_profiles").glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        try:
            p = ModelProfile.model_validate(data.get("model_profile", {}))
        except ValidationError as exc:
            raise SystemExit(f"{path}: {exc}") from None
        out[p.id] = p
    return out


def detect_vram_gb() -> float | None:
    """Largest NVIDIA GPU memory in GB, or None when nvidia-smi is not available."""
    exe = shutil.which("nvidia-smi")
    if exe is None:
        return None
    try:
        out = subprocess.run(
            [exe, "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout
        return max(int(x) for x in out.split()) / 1024
    except (subprocess.SubprocessError, ValueError):
        return None


def fits(p: ModelProfile, vram: float | None) -> bool | None:
    if vram is None or p.vram_gb is None:
        return None
    return p.vram_gb <= vram - (HEADROOM_GB if p.role == "decision" else 0)


def recommended(profiles: dict[str, ModelProfile], vram: float) -> list[str]:
    """Per family the largest core decision model that fits, plus every embedding profile."""
    best: dict[str, ModelProfile] = {}
    for p in profiles.values():
        if p.role != "decision" or p.provider != "ollama" or p.tier != "core" or not fits(p, vram):
            continue
        fam = p.family or p.id
        if fam not in best or (p.vram_gb or 0) > (best[fam].vram_gb or 0):
            best[fam] = p
    emb = [p.id for p in profiles.values() if p.role == "embedding" and p.provider == "ollama"]
    return sorted(p.id for p in best.values()) + sorted(emb)


def cmd_list(profiles: dict[str, ModelProfile], vram: float | None) -> int:
    print(f"GPU memory: {f'{vram:.1f} GB' if vram else 'unknown (use --vram)'}")
    cols = f"{'profile':<17}{'model':<20}{'family':<13}{'size':>6} {'VRAM':>6}  "
    head = cols + f"{'fits':<5}{'thinking':<9}{'tier':<6}license"
    print(head)
    print("-" * len(head))
    for p in sorted(profiles.values(), key=lambda p: (p.role != "decision", p.family or "", p.params_b or 0)):
        if p.provider == "mock":
            continue
        f = fits(p, vram)
        mark = "?" if f is None else ("yes" if f else "no")
        size = f"{p.params_b:g}B" if p.params_b else "-"
        need = f"{p.vram_gb:g}GB" if p.vram_gb else "-"
        think = p.thinking if p.role == "decision" else "-"
        print(
            f"{p.id:<17}{p.model:<20}{(p.family or '-'):<13}{size:>6} {need:>6}  "
            f"{mark:<5}{think:<9}{p.tier:<6}{p.license or '-'}"
        )
    if vram:
        print("\nrecommended for this GPU: " + " ".join(recommended(profiles, vram)))
    return 0


async def _pull_one(p: ModelProfile) -> bool:
    assert p.endpoint
    print(f"{p.id}: pulling {p.model} from {p.endpoint} ...")
    last = ""
    try:
        async with (
            httpx.AsyncClient(base_url=p.endpoint, timeout=httpx.Timeout(None, connect=5)) as client,
            client.stream("POST", "/api/pull", json={"model": p.model, "stream": True}) as resp,
        ):
            if resp.status_code != 200:
                print(f"  failed: HTTP {resp.status_code} {(await resp.aread()).decode()[:200]}")
                return False
            async for line in resp.aiter_lines():
                if not line:
                    continue
                msg = json.loads(line)
                if "error" in msg:
                    print(f"  failed: {msg['error']}")
                    return False
                status = msg.get("status", "")
                if msg.get("total"):
                    status += f" {100 * msg.get('completed', 0) // msg['total']}%"
                if status != last:
                    print(f"  {status}", flush=True)
                    last = status
    except httpx.TransportError as exc:
        print(
            f"  failed: cannot reach Ollama at {p.endpoint} ({type(exc).__name__}); "
            "is 'ollama serve' running?"
        )
        return False
    return True


def cmd_pull(profiles: dict[str, ModelProfile], ids: list[str]) -> int:
    ok = True
    for pid in ids:
        p = profiles[pid]
        if p.provider != "ollama":
            print(f"{pid}: provider {p.provider}; serve {p.model} on that server instead")
            continue
        ok = asyncio.run(_pull_one(p)) and ok
    return 0 if ok else 1


class _Probe(BaseModel):
    answer: int
    word: str


async def _check_one(p: ModelProfile) -> bool:
    adapter = make_adapter(p)
    try:
        info = await adapter.describe()
        if not info.available:
            print(f"{p.id}: UNAVAILABLE - {info.error}")
            return False
        digest = (info.digest or "?")[:19]
        line = f"{p.id}: {p.model} digest={digest} quant={info.quantization} ctx={info.context_length}"
        if p.role == "embedding":
            started = time.monotonic()
            vec = (await adapter.embed(["a short test sentence"]))[0]
            print(f"{line}; embedding dim {len(vec)} in {int((time.monotonic() - started) * 1000)} ms")
            return True
        req = GenerateRequest(
            messages=[
                ChatMessage(role="system", content="Answer with one JSON object only."),
                ChatMessage(
                    role="user", content='What is 2 + 3? Reply as {"answer": <number>, "word": "<any word>"}.'
                ),
            ],
            json_schema=inline_refs(_Probe.model_json_schema()),
            temperature=0,
            max_tokens=p.max_output_tokens,
            timeout_s=p.timeout_s,
            context_window=min(p.context_window, 4096),
        )
        result = await adapter.generate(req)
        try:
            probe = _Probe.model_validate(extract_json(result.text))
            verdict = "valid JSON" + ("" if probe.answer == 5 else f" (answer {probe.answer}, expected 5)")
            good = True
        except (ValueError, ValidationError):
            verdict, good = f"INVALID output: {result.text[:80]!r}", False
        print(
            f"{line}; {verdict}; {result.latency_ms} ms, "
            f"tokens in/out {result.prompt_tokens}/{result.completion_tokens}"
        )
        return good
    except AdapterError as exc:
        print(f"{p.id}: FAILED - {exc}")
        return False
    finally:
        await adapter.aclose()


def cmd_check(profiles: dict[str, ModelProfile], ids: list[str]) -> int:
    results = [asyncio.run(_check_one(profiles[pid])) for pid in ids]
    return 0 if all(results) else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m mas.models", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--root", default="configs", help="configs directory")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ls = sub.add_parser("list", help="show the model catalogue")
    ls.add_argument("--vram", type=float, help="GPU memory in GB (default: detected)")
    pl = sub.add_parser("pull", help="download models through Ollama")
    pl.add_argument("profiles", nargs="*")
    pl.add_argument(
        "--recommended", action="store_true", help="largest fitting model per family + embeddings"
    )
    pl.add_argument("--vram", type=float)
    ck = sub.add_parser("check", help="test call per profile")
    ck.add_argument("profiles", nargs="*", help="default: every non-mock profile")
    args = ap.parse_args(argv)

    profiles = load_profiles(Path(args.root))
    names = getattr(args, "profiles", []) or []
    unknown = sorted(set(names) - set(profiles))
    if unknown:
        print(f"unknown profiles: {unknown}; see 'python -m mas.models list'", file=sys.stderr)
        return 2
    vram = getattr(args, "vram", None) or (detect_vram_gb() if args.cmd in ("list", "pull") else None)
    if args.cmd == "list":
        return cmd_list(profiles, vram)
    if args.cmd == "pull":
        if args.recommended:
            if vram is None:
                print("GPU memory unknown; pass --vram", file=sys.stderr)
                return 2
            names = recommended(profiles, vram)
        if not names:
            print("name profiles to pull, or use --recommended", file=sys.stderr)
            return 2
        return cmd_pull(profiles, names)
    return cmd_check(profiles, names or sorted(p.id for p in profiles.values() if p.provider != "mock"))


if __name__ == "__main__":
    sys.exit(main())
