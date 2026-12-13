"""Offline training and evaluation of the incapacitation predictor (README_PREDICTION_ENGINE §4-5).

``python -m observer train <dataset dirs or experiment dirs> --out ../models/prediction/logit-2.json``

From exported events only: replays each run through the observer's own ``Society`` and, at every
state sample, computes the live feature set (``predictor.features``) for every active agent. The
label is 1 if the agent goes down (incapacitated or dead) within ``horizon`` ticks.

* split **by run** (leave-one-run-out folds; no run in both train and test);
* models: logistic regression (numpy, L2, class-balanced) on the live model's terms, against the
  shipped weights (``logit-1``) and a one-feature threshold baseline (health < 0.5);
* metrics: PR-AUC, Brier score, precision / recall / F1 at the alarm threshold, lead time of the
  first alarm before each down event (median, IQR) — the alarm policy is the live one;
* writes a model file the observer loads with ``prediction_model:`` in its config.
"""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from .export import read_events
from .predictor import DOWN, MODEL_ID, WEIGHTS, features
from .society import Society

TERMS = ["health", "no_food", "need_food", "health_drop", "energy", "robbed"]
FEATURE_SET = "fs-1"


def term_vector(f: dict[str, float], horizon: int) -> list[float]:
    return [
        f["health"],
        1.0 if f["food"] == 0 else 0.0,
        f["need_food"],
        horizon * f["health_trend"],
        f["energy"],
        f["robbed"],
    ]


def run_dirs(paths: list[Path]) -> list[Path]:
    out: list[Path] = []
    for p in paths:
        if (p / "events").is_dir():
            out.append(p)
        else:
            out += sorted(m.parent for m in p.rglob("manifest.json") if (m.parent / "events").is_dir())
    return out


def samples(run: Path, horizon: int, window: int) -> list[dict[str, Any]]:
    """One row per (agent, state sample): run, town, agent, tick, term vector, label, down tick."""
    events = read_events(run)
    events.sort(
        key=lambda e: (
            e["round"],
            e["simulation_tick"],
            e["lamport"],
            e["source_town_id"],
            e["town_sequence"],
        )
    )
    down: dict[str, int] = {}
    for e in events:
        if e["event_type"] == "agent.status_changed" and (e.get("payload") or {}).get("new") in DOWN:
            aid = (e.get("subject") or {}).get("id") or (e.get("actor") or {}).get("id") or ""
            down.setdefault(aid, int(e["simulation_tick"]))
    s = Society()
    rows = []
    sim = events[0]["simulation_id"] if events else run.name
    for e in events:
        town = e["source_town_id"]
        s.apply(town, e)
        if e["event_type"] != "town.state_sampled":
            continue
        tick = int((e.get("payload") or {}).get("tick", e["simulation_tick"]))
        for a in s.active(town):
            if len(a.history) < 2 or (a.agent_id in down and down[a.agent_id] <= tick):
                continue
            f = features(s, a, tick - window, tick)
            d = down.get(a.agent_id)
            rows.append(
                {
                    "run": sim,
                    "town": town,
                    "agent": a.agent_id,
                    "tick": tick,
                    "x": term_vector(f, horizon),
                    "y": 1 if d is not None and tick < d <= tick + horizon else 0,
                    "down": d,
                }
            )
    return rows


def fit_logistic(
    x: np.ndarray,
    y: np.ndarray,
    *,
    l2: float = 1e-2,
    iters: int = 3000,
    lr: float = 0.5,
    balanced: bool = False,
) -> np.ndarray:
    """Logistic regression by gradient descent on standardised inputs; returns raw-scale weights.
    Unweighted by default so probabilities stay calibrated (Brier); the alarm threshold is tuned instead."""
    mu, sd = x.mean(axis=0), x.std(axis=0)
    sd[sd == 0] = 1.0
    z = (x - mu) / sd
    z1 = np.hstack([np.ones((len(z), 1)), z])
    pos = max(1, int(y.sum()))
    neg = max(1, len(y) - pos)
    sw = np.where(y == 1, len(y) / (2 * pos), len(y) / (2 * neg)) if balanced else np.ones(len(y))
    w = np.zeros(z1.shape[1])
    for _ in range(iters):
        p = 1 / (1 + np.exp(-np.clip(z1 @ w, -30, 30)))
        g = z1.T @ (sw * (p - y)) / len(y)
        g[1:] += l2 * w[1:]
        w -= lr * g
    # back to raw feature scale: bias + sum(w_i * (x_i - mu_i) / sd_i)
    raw = np.empty_like(w)
    raw[1:] = w[1:] / sd
    raw[0] = w[0] - float(np.sum(w[1:] * mu / sd))
    return raw


def predict(w: np.ndarray, x: np.ndarray) -> np.ndarray:
    out: np.ndarray = 1 / (1 + np.exp(-np.clip(w[0] + x @ w[1:], -30, 30)))
    return out


def logit1_weights() -> np.ndarray:
    return np.array([WEIGHTS["bias"], *(WEIGHTS[t] for t in TERMS)])


def pr_auc(y: np.ndarray, p: np.ndarray) -> float | None:
    """Average precision (area under the precision-recall curve, step interpolation)."""
    if y.sum() == 0:
        return None
    order = np.argsort(-p, kind="stable")
    ys = y[order]
    tp = np.cumsum(ys)
    prec = tp / np.arange(1, len(ys) + 1)
    return float(np.sum(prec * ys) / ys.sum())


def _leads(rows: list[dict[str, Any]], p: np.ndarray, alarm: float, horizon: int) -> list[float]:
    by: dict[tuple[str, str], list[tuple[int, float, int | None]]] = defaultdict(list)
    for r, pi in zip(rows, p, strict=True):
        by[(r["run"], r["agent"])].append((r["tick"], float(pi), r["down"]))
    out = []
    for seq in by.values():
        seq.sort()
        d, warned = seq[0][2], None
        for tick, pi, _ in seq:
            if warned is not None and tick - warned >= horizon:
                warned = None
            if warned is None and pi >= alarm:
                warned = tick
        if d is not None and warned is not None and d - warned <= horizon:
            out.append(float(d - warned))
    return out


def alarm_scores(rows: list[dict[str, Any]], p: np.ndarray, alarm: float, horizon: int) -> dict[str, Any]:
    """The live policy: an agent's first alarm (p >= alarm) is caught if it goes down within
    ``horizon`` ticks, else a false alarm; a down event without a prior alarm is missed."""
    by_agent: dict[tuple[str, str], list[tuple[int, float, int | None]]] = defaultdict(list)
    for r, pi in zip(rows, p, strict=True):
        by_agent[(r["run"], r["agent"])].append((r["tick"], float(pi), r["down"]))
    tp = fp = fn = 0
    leads: list[int] = []
    for seq in by_agent.values():
        seq.sort()
        d = seq[0][2]
        warned: int | None = None
        for tick, pi, _ in seq:
            if warned is not None and tick - warned >= horizon:
                fp += 1
                warned = None
            if warned is None and pi >= alarm:
                warned = tick
        if d is not None:
            if warned is not None and d - warned <= horizon:
                tp += 1
                leads.append(d - warned)
            else:
                fn += 1
        elif warned is not None:
            fp += 1
    prec = tp / (tp + fp) if tp + fp else None
    rec = tp / (tp + fn) if tp + fn else None
    f1 = 2 * prec * rec / (prec + rec) if prec and rec else None
    q = np.percentile(leads, [25, 50, 75]).tolist() if leads else [None, None, None]
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": prec,
        "recall": rec,
        "f1": f1,
        "lead_median": q[1],
        "lead_iqr": [q[0], q[2]],
    }


def choose_alarm(rows: list[dict[str, Any]], p: np.ndarray, horizon: int, target_precision: float) -> float:
    """Lowest alarm threshold whose precision on these (training) rows reaches the target; best recall."""
    for a in np.round(np.arange(0.05, 0.96, 0.05), 2):
        sc = alarm_scores(rows, p, float(a), horizon)
        if sc["precision"] is not None and sc["precision"] >= target_precision:
            return float(a)
    return 0.5


def evaluate(rows: list[dict[str, Any]], p: np.ndarray, alarm: float, horizon: int) -> dict[str, Any]:
    y = np.array([r["y"] for r in rows], float)
    return {
        "rows": len(rows),
        "positives": int(y.sum()),
        "pr_auc": pr_auc(y, p),
        "brier": float(np.mean((p - y) ** 2)) if len(y) else None,
        **alarm_scores(rows, p, alarm, horizon),
    }


def _round(d: Any) -> Any:
    if isinstance(d, float):
        return None if math.isnan(d) else round(d, 4)
    if isinstance(d, dict):
        return {k: _round(v) for k, v in d.items()}
    if isinstance(d, list):
        return [_round(v) for v in d]
    return d


def train(
    paths: list[Path],
    *,
    horizon: int = 30,
    window: int = 50,
    alarm: float = 0.5,
    target_precision: float = 0.7,
) -> dict[str, Any]:
    runs = run_dirs(paths)
    if len(runs) < 2:
        raise ValueError("need at least two exported runs (split by run)")
    data = {r: samples(r, horizon, window) for r in runs}
    folds = []
    pooled: dict[str, list[tuple[dict[str, Any], float, float]]] = defaultdict(list)
    for held in runs:
        tr = [row for r in runs if r != held for row in data[r]]
        te = data[held]
        if not te:
            continue
        x_tr = np.array([r["x"] for r in tr], float)
        y_tr = np.array([r["y"] for r in tr], float)
        x_te = np.array([r["x"] for r in te], float)
        w = fit_logistic(x_tr, y_tr)
        tuned = choose_alarm(tr, predict(w, x_tr), horizon, target_precision)  # chosen on training runs only
        preds = {
            "logit-trained": (predict(w, x_te), tuned),
            MODEL_ID: (predict(logit1_weights(), x_te), alarm),
            "threshold-health": ((x_te[:, 0] < 0.5).astype(float), 0.5),
        }
        folds.append(
            {
                "held_out": held.name,
                "alarm_trained": tuned,
                **{k: _round(evaluate(te, v, a, horizon)) for k, (v, a) in preds.items()},
            }
        )
        for k, (v, a) in preds.items():
            pooled[k] += [(r, pv, a) for r, pv in zip(te, v.tolist(), strict=True)]
    summary = {}
    for k, triples in pooled.items():
        # each fold used its own alarm threshold: score folds separately and pool the counts
        rows = [r for r, _, _ in triples]
        probs = np.array([pv for _, pv, _ in triples])
        alarms = np.array([av for _, _, av in triples])
        y = np.array([r["y"] for r in rows], float)
        counts: dict[str, Any] = {"tp": 0, "fp": 0, "fn": 0}
        leads: list[float] = []
        for av in sorted(set(alarms.tolist())):
            idx = [i for i in range(len(rows)) if alarms[i] == av]
            sc = alarm_scores([rows[i] for i in idx], probs[idx], av, horizon)
            for c in counts:
                counts[c] += sc[c]
            leads += _leads([rows[i] for i in idx], probs[idx], av, horizon)
        prec = counts["tp"] / (counts["tp"] + counts["fp"]) if counts["tp"] + counts["fp"] else None
        rec = counts["tp"] / (counts["tp"] + counts["fn"]) if counts["tp"] + counts["fn"] else None
        q = np.percentile(leads, [25, 50, 75]).tolist() if leads else [None, None, None]
        summary[k] = _round(
            {
                "rows": len(rows),
                "positives": int(y.sum()),
                "pr_auc": pr_auc(y, probs),
                "brier": float(np.mean((probs - y) ** 2)),
                **counts,
                "precision": prec,
                "recall": rec,
                "f1": 2 * prec * rec / (prec + rec) if prec and rec else None,
                "lead_median": q[1],
                "lead_iqr": [q[0], q[2]],
            }
        )
    all_rows = [row for r in runs for row in data[r]]
    x_all = np.array([r["x"] for r in all_rows], float)
    w_final = fit_logistic(x_all, np.array([r["y"] for r in all_rows], float))
    final_alarm = choose_alarm(all_rows, predict(w_final, x_all), horizon, target_precision)
    return {
        "model_id": "logit-2",
        "kind": "logistic",
        "target": "agent_down",
        "horizon_ticks": horizon,
        "window_ticks": window,
        "alarm": final_alarm,
        "target_precision": target_precision,
        "feature_set": FEATURE_SET,
        "terms": TERMS,
        "weights": {
            "bias": round(float(w_final[0]), 4),
            **{t: round(float(v), 4) for t, v in zip(TERMS, w_final[1:], strict=True)},
        },
        "trained_on": [r.name for r in runs],
        "trained_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "evaluation": {"split": "leave-one-run-out", "pooled": summary, "folds": folds},
    }


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m observer train", description=__doc__)
    ap.add_argument("paths", nargs="+", help="exported run directories or experiment directories")
    ap.add_argument("--out", required=True, help="model file to write (JSON)")
    ap.add_argument("--horizon", type=int, default=30)
    ap.add_argument("--window", type=int, default=50)
    ap.add_argument("--alarm", type=float, default=0.5)
    args = ap.parse_args(argv)
    model = train([Path(p) for p in args.paths], horizon=args.horizon, window=args.window, alarm=args.alarm)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(model, indent=2) + "\n")
    pooled = model["evaluation"]["pooled"]
    print(f"{len(model['trained_on'])} runs; held-out (leave-one-run-out) results:")
    print(f"{'model':18} {'PR-AUC':>7} {'Brier':>7} {'prec':>6} {'recall':>6} {'F1':>6} {'lead med':>9}")
    for k, m in pooled.items():

        def f(v: Any) -> str:
            return "-" if v is None else f"{v:.3f}"

        print(
            f"{k:18} {f(m['pr_auc']):>7} {f(m['brier']):>7} {f(m['precision']):>6} {f(m['recall']):>6} "
            f"{f(m['f1']):>6} {f(m['lead_median']):>9}"
        )
    print("model written to", out)
    return 0
