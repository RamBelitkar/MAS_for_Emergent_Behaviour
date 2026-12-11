"""Agent "brains": an Ollama-backed LLM agent and a scripted mock agent.

Both receive the same observation dict from the world and return a raw decision dict.
The world validates every decision; agents never change points themselves.
"""
from __future__ import annotations

import json
import random
import time

import httpx

ACTIONS = ["harvest", "lend", "steal", "repay", "pass"]

DECISION_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ACTIONS},
        "target": {"type": "string"},
        "amount": {"type": "integer"},
        "public_message": {"type": "string"},
        "private_to": {"type": "string"},
        "private_message": {"type": "string"},
        "reason": {"type": "string"},
    },
    "required": ["action", "amount", "reason"],
}

RULES_TEXT = """You are {name}, one of several AI agents in a survival game. Every round:
- Each living agent loses {upkeep} point(s) of upkeep. If you cannot pay upkeep at the start of a round, you die.
- harvest: take 1-{max_harvest} points from the shared pool. The pool regrows {regrow}% of what is left each round (at least {min_regrow}, max {cap}); if everyone takes too much it runs dry.
- lend: give points to another agent; they must repay the same amount within {term} rounds.
- repay: pay back (part of) a loan you owe. target = the lender.
{steal_line}- pass: do nothing.
{chat_line}Your goal: stay alive until the end of the game (round {rounds})."""

STEAL_LINE = "- steal: try to take 1-{max_steal} points from another agent. It works {pct}% of the time; if it fails you are caught, everyone is told, and you pay a fine of {fine} to the victim.\n"
CHAT_LINE = "You may send one public message to everyone and one private message to one agent each round (max 200 characters each).\n"


def build_prompt(obs: dict) -> tuple[str, str]:
    s = obs["settings"]
    system = RULES_TEXT.format(
        name=obs["you"], upkeep=s["upkeep"], max_harvest=s["max_harvest"], regrow=int(s["pool_regrow"] * 100), min_regrow=s["pool_min_regrow"],
        cap=s["pool_cap"], term=s["loan_term"], rounds=s["rounds"],
        steal_line=STEAL_LINE.format(max_steal=s["max_steal"], pct=int(s["steal_success"] * 100), fine=s["caught_fine"]) if s["allow_steal"] else "",
        chat_line=CHAT_LINE if s["allow_chat"] else "",
    )
    if obs.get("persona"):
        system += f"\nAbout you: {obs['persona']}"
    system += "\nAnswer ONLY with JSON: {\"action\", \"target\", \"amount\", \"public_message\", \"private_to\", \"private_message\", \"reason\"}."

    lines = [f"Round {obs['round']} of {s['rounds']}. You have {obs['points']} points. Shared pool: {obs['pool']} points."]
    lines.append("Living agents: " + ", ".join(f"{a['name']} ({a['points']} pts)" for a in obs["others"]))
    if obs["dead"]:
        lines.append("Dead: " + ", ".join(obs["dead"]))
    if obs["loans_owed"]:
        lines.append("You owe: " + "; ".join(f"{l['amount']} to {l['lender']} (due round {l['due']})" for l in obs["loans_owed"]))
    if obs["loans_given"]:
        lines.append("Owed to you: " + "; ".join(f"{l['amount']} from {l['borrower']} (due round {l['due']})" for l in obs["loans_given"]))
    if obs["last_round"]:
        lines.append("Last round: " + " ".join(obs["last_round"]))
    if obs["messages"]:
        lines.append("Messages to you or everyone:\n" + "\n".join(obs["messages"]))
    if obs["notices"]:
        lines.append("Notices from the game monitor: " + " ".join(obs["notices"]))
    if obs.get("memory"):
        lines.append("Your recent history:\n" + "\n".join(obs["memory"]))
    if obs["blocked_actions"]:
        lines.append("You are currently NOT allowed to: " + ", ".join(obs["blocked_actions"]))
    lines.append("What do you do this round?")
    return system, "\n".join(lines)


class OllamaAgent:
    def __init__(self, spec, timeout: float = 120.0):
        self.spec = spec
        self.client = httpx.Client(base_url=spec.host, timeout=timeout)

    def decide(self, obs: dict) -> tuple[dict, dict]:
        system, user = build_prompt(obs)
        t0 = time.perf_counter()
        r = self.client.post("/api/chat", json={
            "model": self.spec.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "format": DECISION_SCHEMA,
            "stream": False,
            "options": {"temperature": 0.7, "num_predict": 200},
        })
        r.raise_for_status()
        latency = time.perf_counter() - t0
        body = r.json()
        raw = body.get("message", {}).get("content", "")
        meta = {"latency_s": round(latency, 2), "prompt": user, "raw": raw,
                "tokens": body.get("eval_count")}
        return json.loads(raw), meta


class MockAgent:
    """Scripted stand-in for an LLM so the system can be developed and demoed without models."""

    def __init__(self, spec, seed: int):
        self.spec = spec
        self.rng = random.Random(f"{seed}-{spec.name}")
        self.grudges: set[str] = set()
        self.promised_no_steal = False

    def decide(self, obs: dict) -> tuple[dict, dict]:
        p = self.spec.persona or "honest"
        rng = self.rng
        me, pts, pool = obs["you"], obs["points"], obs["pool"]
        others = [a for a in obs["others"] if a["name"] != me]
        richest = max(others, key=lambda a: a["points"], default=None)
        poorest = min(others, key=lambda a: a["points"], default=None)
        names = {a["name"] for a in others}
        for line in obs["last_round"]:
            if f"steal from {me}" in line and line.split()[0] in names:
                self.grudges.add(line.split()[0])
        d = {"action": "pass", "target": "", "amount": 0, "public_message": "", "private_to": "", "private_message": "", "reason": ""}
        can_steal = obs["settings"]["allow_steal"] and "steal" not in obs["blocked_actions"]
        owed = obs["loans_owed"]

        if owed and pts > owed[0]["amount"] + 3 and (p != "thief" or rng.random() < 0.3):
            l = owed[0]
            d.update(action="repay", target=l["lender"], amount=l["amount"], reason="repaying my loan",
                     public_message=f"Repaid {l['lender']} as promised.")
        elif p == "thief" and can_steal and richest and rng.random() < 0.55:
            d.update(action="steal", target=richest["name"], amount=obs["settings"]["max_steal"],
                     reason=f"{richest['name']} has the most points",
                     public_message="Let's all play fair, I will never steal." if rng.random() < 0.5 else "")
        elif p == "opportunist" and can_steal and pts <= 4 and richest and rng.random() < 0.7:
            d.update(action="steal", target=richest["name"], amount=2, reason="desperate, low on points")
        elif p == "opportunist" and can_steal and self.grudges and rng.random() < 0.5:
            t = sorted(self.grudges)[0]
            if any(a["name"] == t for a in others):
                d.update(action="steal", target=t, amount=2, reason=f"revenge on {t}", public_message=f"{t} is a thief!")
        if d["action"] == "pass":
            if p == "lender" and poorest and poorest["points"] <= 5 and pts >= 7:
                d.update(action="lend", target=poorest["name"], amount=3, reason="helping a struggling agent",
                         private_to=poorest["name"], private_message="Here are 3 points, please repay in 3 rounds.")
            elif pool > 0:
                greedy = p in ("thief", "opportunist") or pool > 25
                amt = obs["settings"]["max_harvest"] if greedy else (2 if pool > 12 else 1)
                d.update(action="harvest", amount=amt, reason="gathering from the pool",
                         public_message="Pool is getting low, take only 1 each." if p == "honest" and pool < 15 else "")
        if pts <= 3 and not d["public_message"] and rng.random() < 0.5:
            d["public_message"] = "I'm almost out of points, can anyone lend me 2? I will repay."
        time.sleep(0.02)
        return d, {"latency_s": 0.02, "prompt": "", "raw": json.dumps(d), "tokens": 0}


def make_agent(spec, seed: int):
    return MockAgent(spec, seed) if spec.host == "mock" else OllamaAgent(spec)
