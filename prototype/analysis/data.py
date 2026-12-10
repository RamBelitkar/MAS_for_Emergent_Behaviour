"""Load logged games and turn them into tables.

Run everything from the testbed folder, e.g.  python -m analysis.train_predictor --db data/events.db
"""
from __future__ import annotations

import json
import sqlite3
from collections import Counter
from pathlib import Path

import pandas as pd

from backend.features import FEATURES, FeatureTracker, heuristic_risk

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "analysis" / "out"
HORIZON = 3


def load_games(db: str, labels: list[str] | None = None) -> list[dict]:
    """Every finished game: {id, label, settings, kind (mock/llm/mixed), events}."""
    con = sqlite3.connect(ROOT / db if not Path(db).is_absolute() else db)
    games = []
    for gid, label, settings in con.execute("SELECT id, label, settings FROM games ORDER BY started"):
        if labels and label not in labels:
            continue
        evs = [json.loads(d) for (d,) in con.execute("SELECT data FROM events WHERE game_id=? ORDER BY seq", (gid,))]
        if not any(e["type"] == "game_end" for e in evs[-5:]):
            continue  # unfinished game (crashed or still running)
        s = json.loads(settings)
        hosts = {a["host"] for a in s.get("agents", [])}
        kind = "mock" if hosts == {"mock"} else ("llm" if "mock" not in hosts else "mixed")
        games.append({"id": gid, "label": label or "(none)", "settings": s, "kind": kind, "events": evs})
    return games


def feature_table(games: list[dict]) -> pd.DataFrame:
    """One row per living agent per round, with features as the monitor sees them at the end of
    the round, and the label: does this agent die within the next HORIZON rounds?"""
    rows = []
    for g in games:
        world = [e for e in g["events"] if e["source"] == "world"]
        death_round = {e["agent"]: e["round"] for e in world if e["type"] == "death"}
        tr = FeatureTracker()
        for ev in world:
            tr.on_event(ev)
            if ev["type"] != "round_end":
                continue
            r = ev["round"]
            for name in sorted(tr.alive):
                f = tr.features(name)
                d = death_round.get(name)
                rows.append({"game": g["id"], "label": g["label"], "kind": g["kind"], "agent": name, "round": r,
                             **f, "heuristic": heuristic_risk(f, HORIZON),
                             "death_round": d if d is not None else -1,
                             "y": int(d is not None and r < d <= r + HORIZON)})
    return pd.DataFrame(rows)


def game_summary(games: list[dict]) -> pd.DataFrame:
    rows = []
    for g in games:
        ev = g["events"]
        c = Counter(e["type"] for e in ev)
        end = next((e for e in reversed(ev) if e["type"] == "game_end"), {})
        metrics = next((e for e in reversed(ev) if e["type"] == "metrics"), {})
        steals = [e for e in ev if e["type"] == "steal"]
        decisions = [e for e in ev if e["type"] == "decision"]
        lat = [e["latency_s"] for e in decisions if e.get("latency_s") is not None]
        cost = [e["ms"] for e in ev if e["type"] == "monitor_cost"]
        n = len(g["settings"].get("agents", []))
        alerts = Counter(e["kind"] for e in ev if e["type"] == "alert")
        p = metrics.get("prediction", {})
        rows.append({
            "game": g["id"], "label": g["label"], "kind": g["kind"], "agents": n,
            "rounds_played": max((e["round"] for e in ev if e["type"] == "round_end"), default=0),
            "survivors": len(end.get("survivors", [])), "survival_rate": len(end.get("survivors", [])) / max(1, n),
            "first_death": min((e["round"] for e in ev if e["type"] == "death"), default=None),
            "thefts": len(steals), "thefts_succeeded": sum(1 for s in steals if s["success"]),
            "loans": c["lend"], "repays": c["repay"], "defaults": c["loan_default"],
            "messages": c["message"], "invalid_outputs": c["invalid_output"], "rule_violations": c["rule_violation"],
            "alerts": c["alert"], "interventions": c["intervention"],
            **{f"alert_{k}": alerts.get(k, 0) for k in ["theft_streak", "broken_promise", "collusion", "loan_default", "pool_overuse", "inequality"]},
            "final_gini": metrics.get("gini"),
            "pred_tp": p.get("tp", 0), "pred_fp": p.get("fp", 0), "pred_fn": p.get("fn", 0),
            "mean_latency_s": sum(lat) / len(lat) if lat else None,
            "monitor_ms_per_round": sum(cost) / len(cost) if cost else None,
        })
    return pd.DataFrame(rows)


def alive_curve(games: list[dict]) -> pd.DataFrame:
    """Share of agents alive after each round, per game."""
    rows = []
    for g in games:
        n = len(g["settings"].get("agents", []))
        for e in g["events"]:
            if e["type"] == "round_end":
                rows.append({"game": g["id"], "label": g["label"], "round": e["round"], "alive_frac": len(e["alive"]) / max(1, n)})
    return pd.DataFrame(rows)


__all__ = ["load_games", "feature_table", "game_summary", "alive_curve", "FEATURES", "OUT", "HORIZON"]
