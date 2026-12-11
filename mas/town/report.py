"""Run report from a town's event log: decisions, model telemetry, memory (``--report``).

Reads only logged events, so it works on any stored run, live or finished.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from mas.storage.store import TownStore


def _pct(values: list[int], q: float) -> int:
    if not values:
        return 0
    s = sorted(values)
    return s[min(len(s) - 1, int(q * len(s)))]


@dataclass
class ProfileStats:
    calls: int = 0
    succeeded: int = 0
    errors: Counter[str] = field(default_factory=Counter)
    purposes: Counter[str] = field(default_factory=Counter)
    latency_ms: list[int] = field(default_factory=list)
    queue_wait_ms: list[int] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass
class RunReport:
    tick: int = 0
    events: int = 0
    decisions: Counter[str] = field(default_factory=Counter)  # action type
    lost: Counter[str] = field(default_factory=Counter)
    invalid: int = 0
    deferred: int = 0
    outcomes: Counter[str] = field(default_factory=Counter)
    memory: Counter[str] = field(default_factory=Counter)
    profiles: dict[str, ProfileStats] = field(default_factory=lambda: defaultdict(ProfileStats))
    models: list[dict[str, Any]] = field(default_factory=list)
    prompt_versions: Counter[str] = field(default_factory=Counter)
    per_agent: dict[str, Counter[str]] = field(default_factory=lambda: defaultdict(Counter))
    social: Counter[str] = field(default_factory=Counter)  # institution.* / governance.* events
    world: dict[str, Any] | None = None  # last saved world state

    @property
    def decision_calls(self) -> int:
        return sum(p.purposes["decision"] for p in self.profiles.values())

    @property
    def invalid_rate(self) -> float:
        attempts = sum(p.succeeded for p in self.profiles.values())
        return self.invalid / attempts if attempts else 0.0


def summarize(store: TownStore) -> RunReport:
    r = RunReport()
    run = store.run()
    r.tick = run.tick if run else 0
    if run is not None and isinstance(run.snapshot, dict):
        r.world = run.snapshot.get("world")
    for env in store.events():
        r.events += 1
        t, p = env.event_type, env.payload
        if t == "agent.decision_proposed":
            action = p["proposal"]["action_type"]
            r.decisions[action] += 1
            r.prompt_versions[p["prompt_template_version"]] += 1
            r.per_agent[p["proposal"]["agent_id"]][action] += 1
        elif t == "agent.decision_lost":
            r.lost[p["reason"].split(":")[0]] += 1
        elif t == "agent.decision_invalid":
            r.invalid += 1
        elif t == "agent.decision_deferred":
            r.deferred += 1
        elif t.startswith("world.action_"):
            r.outcomes[t.removeprefix("world.action_")] += 1
        elif t.startswith(("institution.", "governance.")):
            r.social[t] += 1
        elif t.startswith("memory."):
            r.memory[t.removeprefix("memory.")] += 1
        elif t == "model.profile_described":
            r.models.append(p)
        elif t == "model.call_completed":
            s = r.profiles[p["profile_id"]]
            s.calls += 1
            s.purposes[p["purpose"]] += 1
            if p["success"]:
                s.succeeded += 1
                s.latency_ms.append(p["latency_ms"])
                s.queue_wait_ms.append(p["queue_wait_ms"])
                s.prompt_tokens += p["prompt_tokens"]
                s.completion_tokens += p["completion_tokens"]
            else:
                s.errors[p.get("error_class") or "unknown"] += 1
    return r


def format_report(r: RunReport) -> str:
    lines = [f"tick {r.tick}, {r.events} events"]
    total = sum(r.decisions.values())
    lines.append(
        f"decisions: {total} proposed, {sum(r.lost.values())} lost {dict(r.lost)}, {r.deferred} deferred"
    )
    lines.append("  by action: " + ", ".join(f"{a} {n}" for a, n in r.decisions.most_common()))
    if r.prompt_versions:
        lines.append(
            "  prompt versions: " + ", ".join(f"{v} {n}" for v, n in r.prompt_versions.most_common())
        )
    lines.append("world outcomes: " + ", ".join(f"{k} {v}" for k, v in sorted(r.outcomes.items())))
    lines.append(f"invalid model outputs: {r.invalid} ({r.invalid_rate:.1%} of answered calls)")
    for m in r.models:
        state = "ok" if m.get("available", True) else f"UNAVAILABLE: {m.get('error')}"
        lines.append(
            f"model {m['profile_id']}: {m['provider']} {m['model']} digest={m.get('digest')} [{state}]"
        )
    for pid, s in sorted(r.profiles.items()):
        n = max(1, s.succeeded)
        lat = s.latency_ms
        lines.append(
            f"profile {pid}: {s.calls} calls, {s.succeeded} ok, errors {dict(s.errors)}; "
            f"latency ms mean {sum(lat) // n} p50 {_pct(lat, 0.5)} p95 {_pct(lat, 0.95)}; "
            f"queue wait p95 {_pct(s.queue_wait_ms, 0.95)} ms; tokens in/out "
            f"{s.prompt_tokens}/{s.completion_tokens} "
            f"(mean {s.prompt_tokens // n}/{s.completion_tokens // n})"
        )
        lines.append("  purposes: " + ", ".join(f"{k} {v}" for k, v in s.purposes.most_common()))
    if r.memory:
        lines.append("memory: " + ", ".join(f"{k} {v}" for k, v in sorted(r.memory.items())))
    if r.social:
        lines.append("groups and proposals: " + ", ".join(f"{k} {v}" for k, v in sorted(r.social.items())))
    if r.world:
        from mas.observer.metrics.power import format_power, snapshot

        lines += format_power(snapshot(r.world))
    return "\n".join(lines)
