"""Check the lab PCs before a game: reachable? model installed? how fast? valid JSON?

  python -m backend.labcheck http://192.168.1.21:11434 http://192.168.1.22:11434 --model qwen2.5:3b

For each host it lists the installed models, then sends ONE real game turn and reports the
time taken and whether the answer is a valid decision.
"""
from __future__ import annotations

import argparse
import json
import time

import httpx

from .agents import DECISION_SCHEMA, build_prompt
from .config import GameSettings


def sample_obs(settings: GameSettings) -> dict:
    return {
        "you": "Asha", "round": 4, "points": 6, "pool": 22, "settings": settings.to_dict(), "persona": "",
        "others": [{"name": "Bheem", "points": 12}, {"name": "Chitra", "points": 3}, {"name": "Asha", "points": 6}],
        "dead": [], "loans_owed": [], "loans_given": [],
        "last_round": ["Bheem was caught trying to steal from Chitra and paid a fine of 1."],
        "messages": ["Chitra (public): I'm almost out of points, can anyone lend me 2? I will repay."],
        "notices": [], "memory": [], "blocked_actions": [],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("hosts", nargs="+", help="Ollama URLs, e.g. http://192.168.1.21:11434")
    ap.add_argument("--model", default="qwen2.5:3b", help="model to test (default qwen2.5:3b)")
    ap.add_argument("--turns", type=int, default=1, help="game turns to time per host")
    a = ap.parse_args()

    system, user = build_prompt(sample_obs(GameSettings()))
    for host in a.hosts:
        print(f"\n== {host}")
        try:
            tags = httpx.get(f"{host}/api/tags", timeout=5).json()
        except Exception as e:
            print(f"  NOT REACHABLE ({type(e).__name__}). Check: same network? OLLAMA_HOST=0.0.0.0 set and Ollama restarted? firewall port 11434 open?")
            continue
        models = [m["name"] for m in tags.get("models", [])]
        print(f"  reachable, models: {', '.join(models) or 'none'}")
        model = a.model if a.model in models else next((m for m in models if m.startswith(a.model.split(':')[0])), None)
        if not model:
            print(f"  model {a.model} not installed. On that PC run: ollama pull {a.model}")
            continue
        for t in range(a.turns):
            t0 = time.perf_counter()
            try:
                r = httpx.post(f"{host}/api/chat", timeout=300, json={
                    "model": model, "stream": False, "format": DECISION_SCHEMA,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                    "options": {"temperature": 0.7, "num_predict": 200},
                })
                r.raise_for_status()
            except Exception as e:
                print(f"  turn {t + 1}: request failed ({type(e).__name__}: {e})")
                break
            dt = time.perf_counter() - t0
            body = r.json()
            raw = body.get("message", {}).get("content", "")
            toks, ns = body.get("eval_count") or 0, body.get("eval_duration") or 0
            speed = f"{toks / (ns / 1e9):.1f} tokens/s" if ns else "?"
            try:
                d = json.loads(raw)
                ok = d.get("action") in DECISION_SCHEMA["properties"]["action"]["enum"]
                verdict = f"valid: {d.get('action')} {d.get('target') or ''} {d.get('amount') or ''} | reason: {str(d.get('reason'))[:90]}"
            except Exception:
                ok, verdict = False, f"NOT valid JSON: {raw[:120]!r}"
            note = " (first call includes loading the model)" if t == 0 else ""
            print(f"  turn {t + 1}: {dt:.1f} s{note}, {speed}, {'OK' if ok else 'BAD'} -> {verdict}")


if __name__ == "__main__":
    main()
