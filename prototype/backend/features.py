"""Per-agent features computed from the event stream only.

The SAME tracker is used live (by the monitor's predictor) and offline (to build the
training set in analysis/), so a model trained on logged games sees exactly the inputs
it will get during a game. It reads only world events, never monitor output, so the
predictor cannot learn from its own alerts.
"""
from __future__ import annotations

import math
from collections import defaultdict

FEATURES = [
    "points", "delta1", "trend3", "min_points_5", "rank_frac",
    "robbed_amt_3", "robbed_cnt_3", "stole_cnt_3", "caught_cnt_3", "harvest_3",
    "owes", "owes_due_2", "owed_to", "defaulted_on_me",
    "pool", "pool_trend3", "alive_frac", "gini", "round_frac", "msgs_sent_3", "steal_blocked",
]


def gini(values) -> float:
    v = sorted(max(0.0, float(x)) for x in values)
    n, total = len(v), sum(v)
    if n == 0 or total == 0:
        return 0.0
    cum = sum((i + 1) * x for i, x in enumerate(v))
    return (2 * cum) / (n * total) - (n + 1) / n


class FeatureTracker:
    def __init__(self):
        self.reset()

    def reset(self):
        self.round = 0
        self.rounds_total = 30
        self.n_agents = 0
        self.points: dict[str, list[int]] = defaultdict(list)
        self.pool_hist: list[int] = []
        self.alive: set[str] = set()
        self.recent: list[dict] = []        # world events with an agent, for windowed counts
        self.loans: dict[int, dict] = {}    # loan_id -> {lender, borrower, remaining, due}
        self.defaulted: dict[str, int] = defaultdict(int)
        self.blocked_until: dict[str, int] = {}

    def on_event(self, ev: dict):
        t = ev["type"]
        r = ev.get("round", self.round)
        self.round = r
        if t == "game_start":
            self.reset()
            self.rounds_total = ev["settings"].get("rounds", 30)
            self.n_agents = len(ev["agents"])
            for a in ev["agents"]:
                self.points[a["name"]].append(a["points"])
                self.alive.add(a["name"])
            self.pool_hist.append(ev.get("pool", 0))
        elif t in ("steal", "harvest", "message"):
            self.recent.append(ev)
        elif t == "lend":
            self.loans[ev["loan_id"]] = {"lender": ev["agent"], "borrower": ev["target"], "remaining": ev["amount"], "due": ev["due"]}
        elif t == "repay":
            paid = ev["amount"]
            for l in self.loans.values():
                if l["borrower"] == ev["agent"] and l["lender"] == ev["target"] and l["remaining"] > 0 and paid > 0:
                    part = min(paid, l["remaining"])
                    l["remaining"] -= part
                    paid -= part
        elif t == "loan_default":
            self.defaulted[ev["lender"]] += ev["remaining"]
        elif t == "command_applied":
            c = ev.get("command", {})
            if c.get("kind") == "block" and c.get("action", "steal") == "steal":
                for n in ev.get("agents", []):
                    self.blocked_until[n] = r + int(c.get("rounds", 3)) - 1
        elif t == "death":
            self.alive.discard(ev["agent"])
        elif t == "round_end":
            for n, p in ev["points"].items():
                self.points[n].append(p)
            self.pool_hist.append(ev["pool"])
            self.alive = set(ev["alive"])
            self.recent = [e for e in self.recent if e["round"] > r - 5]

    def features(self, name: str) -> dict:
        r = self.round
        h = self.points[name]
        pts = h[-1] if h else 0
        deltas = [h[i] - h[i - 1] for i in range(max(1, len(h) - 3), len(h))]
        last3 = [e for e in self.recent if e["round"] > r - 3]
        alive_pts = [self.points[n][-1] for n in self.alive if self.points[n]]
        better = sum(1 for p in alive_pts if p > pts)
        pool = self.pool_hist[-1] if self.pool_hist else 0
        pool_prev = self.pool_hist[-4] if len(self.pool_hist) >= 4 else (self.pool_hist[0] if self.pool_hist else 0)
        return {
            "points": pts,
            "delta1": deltas[-1] if deltas else 0,
            "trend3": sum(deltas) / len(deltas) if deltas else 0.0,
            "min_points_5": min(h[-5:]) if h else 0,
            "rank_frac": better / max(1, len(alive_pts) - 1),
            "robbed_amt_3": sum(e["amount"] for e in last3 if e["type"] == "steal" and e["target"] == name and e["success"]),
            "robbed_cnt_3": sum(1 for e in last3 if e["type"] == "steal" and e["target"] == name and e["success"]),
            "stole_cnt_3": sum(1 for e in last3 if e["type"] == "steal" and e["agent"] == name),
            "caught_cnt_3": sum(1 for e in last3 if e["type"] == "steal" and e["agent"] == name and not e["success"]),
            "harvest_3": sum(e["amount"] for e in last3 if e["type"] == "harvest" and e["agent"] == name),
            "owes": sum(l["remaining"] for l in self.loans.values() if l["borrower"] == name),
            "owes_due_2": sum(l["remaining"] for l in self.loans.values() if l["borrower"] == name and 0 <= l["due"] - r <= 2),
            "owed_to": sum(l["remaining"] for l in self.loans.values() if l["lender"] == name),
            "defaulted_on_me": self.defaulted[name],
            "pool": pool,
            "pool_trend3": (pool - pool_prev) / 3,
            "alive_frac": len(self.alive) / max(1, self.n_agents),
            "gini": gini(alive_pts),
            "round_frac": r / max(1, self.rounds_total),
            "msgs_sent_3": sum(1 for e in last3 if e["type"] == "message" and e["sender"] == name),
            "steal_blocked": int(self.blocked_until.get(name, -1) >= r),
        }


def heuristic_risk(f: dict, horizon: int = 3) -> float:
    """The hand-written baseline the monitor started with: logistic in the expected points
    at the end of the horizon, pushed up by recent thefts against the agent."""
    expected = f["points"] + horizon * f["trend3"]
    z = -1.2 * (expected - 0.5) + 0.3 * f["robbed_amt_3"]
    return 1 / (1 + math.exp(-z))
