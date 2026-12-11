"""Train and evaluate the death predictor (survey RQ3: prediction with a measured lead time).

  python -m analysis.train_predictor --db data/events.db            # real (LLM) games
  python -m analysis.train_predictor --db data/mock.db              # pipeline test

Compares three predictors with cross-validation split BY GAME (no game is in both train and test):
  heuristic  - the monitor's hand-written formula (no training)
  logistic   - logistic regression on the shared features
  gbm        - gradient-boosted trees on the same features

Two kinds of score are reported:
  * per agent-round: AUROC and average precision for "dies within 3 rounds"
  * per death, replaying the monitor's own warning rule: recall, precision of warnings,
    false alarms per game, and LEAD TIME (rounds between the first warning and the death)

The best model is refitted on all games and saved to analysis/out/death_model.joblib,
which the live monitor uses when a game is started with predictor = "learned".
"""
from __future__ import annotations

import argparse
import json
import time

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, precision_recall_curve, roc_auc_score
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .data import FEATURES, HORIZON, OUT, feature_table, load_games

THRESHOLDS = [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95]


def make_models():
    return {
        "logistic": make_pipeline(StandardScaler(), LogisticRegression(max_iter=3000, class_weight="balanced")),
        "gbm": HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, class_weight="balanced", random_state=0),
    }


def warning_eval(df, score_col: str, thr: float) -> dict:
    """Replay the monitor's warning rule on scores: a warning opens when score >= thr; it is a hit
    if the agent dies while it is open, a false alarm if it stays quiet for HORIZON rounds."""
    tp = fp = fn = 0
    leads = []
    for (_, agent), g in df.groupby(["game", "agent"], sort=False):
        g = g.sort_values("round")
        d = int(g["death_round"].iloc[0])
        open_at = None
        for r, s in zip(g["round"], g[score_col]):
            if s >= thr and open_at is None:
                open_at = r
            elif open_at is not None and r - open_at >= HORIZON and s < thr:
                fp += 1
                open_at = None
        if d > 0:
            if open_at is not None:
                tp += 1
                leads.append(d - open_at)
            else:
                fn += 1
        elif open_at is not None:
            fp += 1
    n_games = df["game"].nunique()
    return {"threshold": thr, "deaths": tp + fn, "caught": tp, "missed": fn, "false_alarms": fp,
            "recall": tp / (tp + fn) if tp + fn else None,
            "precision": tp / (tp + fp) if tp + fp else None,
            "false_alarms_per_game": fp / n_games if n_games else None,
            "mean_lead": float(np.mean(leads)) if leads else None,
            "median_lead": float(np.median(leads)) if leads else None,
            "leads": leads}


def f1(m):
    p, r = m["precision"] or 0, m["recall"] or 0
    return 2 * p * r / (p + r) if p + r else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/events.db")
    ap.add_argument("--labels", nargs="*", help="only games with these experiment labels")
    ap.add_argument("--kind", choices=["mock", "llm", "all"], default="all")
    ap.add_argument("--no-save", action="store_true", help="do not overwrite the model used by the live monitor")
    a = ap.parse_args()

    games = load_games(a.db, a.labels)
    if a.kind != "all":
        games = [g for g in games if g["kind"] == a.kind]
    df = feature_table(games)
    if df.empty or df["y"].sum() < 5 or df["game"].nunique() < 3:
        print(f"Not enough data: {df['game'].nunique() if not df.empty else 0} games, {int(df['y'].sum()) if not df.empty else 0} positive rows. "
              "Need at least 3 finished games with deaths.")
        return
    kinds = sorted(df["kind"].unique())
    print(f"{df['game'].nunique()} games ({', '.join(kinds)}), {len(df)} agent-rounds, {int(df['y'].sum())} positive "
          f"({df['y'].mean():.1%}), {int((df.groupby(['game', 'agent'])['death_round'].first() > 0).sum())} deaths")

    X, y, groups = df[FEATURES].values, df["y"].values, df["game"].values
    k = min(5, df["game"].nunique())
    for name in make_models():
        df[name] = np.nan
    for tr, te in GroupKFold(n_splits=k).split(X, y, groups):
        for name, m in make_models().items():
            m.fit(X[tr], y[tr])
            df.loc[df.index[te], name] = m.predict_proba(X[te])[:, 1]

    results = {}
    for name in ["heuristic", "logistic", "gbm"]:
        s = df[name].values
        ops = [warning_eval(df, name, t) for t in THRESHOLDS]
        best = max(ops, key=f1)
        results[name] = {"auroc": roc_auc_score(y, s), "ap": average_precision_score(y, s),
                         "at_0.5": next(o for o in ops if o["threshold"] == 0.5), "best_f1": best, "operating_points": ops}
    base_rate = float(y.mean())

    OUT.mkdir(parents=True, exist_ok=True)
    print(f"\n{'model':<10} {'AUROC':>6} {'AP':>6} | at its best threshold: {'thr':>4} {'recall':>6} {'prec':>6} {'FA/game':>7} {'lead':>5}")
    for n, r in results.items():
        b = r["best_f1"]
        print(f"{n:<10} {r['auroc']:6.3f} {r['ap']:6.3f} | {b['threshold']:>26} {b['recall'] or 0:6.2f} {b['precision'] or 0:6.2f} "
              f"{b['false_alarms_per_game'] or 0:7.2f} {b['mean_lead'] or 0:5.2f}")
    print(f"(AP of a random predictor = base rate = {base_rate:.3f})")

    # ---- figures
    fig, ax = plt.subplots(1, 2, figsize=(10, 4))
    for n, c in zip(results, ["#8a857a", "#2f5d8a", "#b5523b"]):
        p, r, _ = precision_recall_curve(y, df[n])
        ax[0].plot(r, p, label=f"{n} (AP {results[n]['ap']:.2f})", color=c)
        leads = results[n]["best_f1"]["leads"]
        if leads:
            ax[1].hist(leads, bins=range(0, max(leads) + 2), alpha=.55, label=f"{n} (thr {results[n]['best_f1']['threshold']})", color=c)
    ax[0].axhline(base_rate, ls=":", color="#999", lw=1)
    ax[0].set(xlabel="recall", ylabel="precision", title=f"Dies within {HORIZON} rounds: precision-recall")
    ax[1].set(xlabel="rounds of warning before death", ylabel="deaths", title="Lead time of caught deaths")
    for x in ax:
        x.legend(fontsize=8, frameon=False)
        x.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "predictor_curves.png", dpi=160)
    plt.close(fig)

    lr = make_models()["logistic"].fit(X, y)
    coefs = sorted(zip(FEATURES, lr[-1].coef_[0]), key=lambda t: abs(t[1]))
    fig, ax = plt.subplots(figsize=(6, 5.5))
    ax.barh([c[0] for c in coefs], [c[1] for c in coefs], color=["#b3261e" if c[1] > 0 else "#2e7d5b" for c in coefs])
    ax.set(title="Logistic regression weights (standardised features)\nred = raises death risk", xlabel="weight")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "predictor_weights.png", dpi=160)
    plt.close(fig)

    # ---- save
    best_name = max(["logistic", "gbm"], key=lambda n: results[n]["ap"])
    clean = {n: {**r, "operating_points": [{k2: v for k2, v in o.items() if k2 != "leads"} for o in r["operating_points"]],
                 "at_0.5": {k2: v for k2, v in r["at_0.5"].items() if k2 != "leads"},
                 "best_f1": {k2: v for k2, v in r["best_f1"].items() if k2 != "leads"}} for n, r in results.items()}
    summary = {"db": a.db, "kinds": kinds, "games": int(df["game"].nunique()), "agent_rounds": len(df),
               "positive_rate": base_rate, "horizon": HORIZON, "folds": k, "models": clean, "saved_model": best_name,
               "weights_logistic": {f: float(w) for f, w in zip(FEATURES, lr[-1].coef_[0])},
               "created": time.strftime("%Y-%m-%d %H:%M")}
    (OUT / "predictor_metrics.json").write_text(json.dumps(summary, indent=2))
    if not a.no_save:
        final = make_models()[best_name].fit(X, y)
        thr = results[best_name]["best_f1"]["threshold"]
        joblib.dump({"model": final, "features": FEATURES, "threshold": thr,
                     "info": {"name": best_name, "trained_on": a.db, "kinds": kinds, "games": int(df["game"].nunique()),
                              "cv_ap": round(results[best_name]["ap"], 3), "created": summary["created"]}},
                    OUT / "death_model.joblib")
        print(f"\nSaved {best_name} (threshold {thr}) to analysis/out/death_model.joblib — start a game with predictor 'learned' to use it live.")
        if kinds == ["mock"]:
            print("NOTE: trained on MOCK games. Retrain on LLM games before using it for results.")
    print("Wrote analysis/out/predictor_metrics.json, predictor_curves.png, predictor_weights.png")


if __name__ == "__main__":
    main()
