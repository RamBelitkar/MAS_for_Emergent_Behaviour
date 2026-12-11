"""Experiment report: compares conditions (experiment labels) and writes tables, figures and a
Markdown summary for the paper.

  python -m analysis.report --db data/events.db                     # all labels
  python -m analysis.report --db data/events.db --baseline baseline # test every label against it

Outputs in analysis/out/: report.md, conditions.csv, games.csv, and figures (fig_*.png).
"""
from __future__ import annotations

import argparse
import json
import time

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.stats import mannwhitneyu

from .data import OUT, alive_curve, game_summary, load_games

PALETTE = ["#2f5d8a", "#b5523b", "#3d7d6b", "#c08a1e", "#7a4e8c", "#6b7a2e"]
METRICS = [
    ("survival_rate", "Survival rate", "{:.0%}"),
    ("first_death", "Round of first death", "{:.1f}"),
    ("thefts", "Theft attempts", "{:.1f}"),
    ("thefts_succeeded", "Successful thefts", "{:.1f}"),
    ("loans", "Loans", "{:.1f}"),
    ("defaults", "Loan defaults", "{:.2f}"),
    ("messages", "Messages", "{:.1f}"),
    ("alerts", "Monitor alerts", "{:.1f}"),
    ("interventions", "Governor interventions", "{:.1f}"),
    ("final_gini", "Final inequality (Gini)", "{:.2f}"),
    ("invalid_outputs", "Invalid LLM outputs", "{:.1f}"),
    ("rule_violations", "Rule violations", "{:.1f}"),
    ("mean_latency_s", "Seconds per decision", "{:.2f}"),
    ("monitor_ms_per_round", "Monitor cost (ms/round)", "{:.2f}"),
]


def style(ax):
    ax.spines[["top", "right"]].set_visible(False)
    ax.tick_params(labelsize=8)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/events.db")
    ap.add_argument("--labels", nargs="*", help="only these experiment labels (default: all)")
    ap.add_argument("--baseline", help="label to test the others against (default: the first label)")
    a = ap.parse_args()

    games = load_games(a.db, a.labels)
    if not games:
        print("No finished games found.")
        return
    gs = game_summary(games)
    labels = a.labels or list(dict.fromkeys(gs["label"]))
    base = a.baseline or labels[0]
    kinds = sorted(gs["kind"].unique())
    OUT.mkdir(parents=True, exist_ok=True)
    gs.to_csv(OUT / "games.csv", index=False)

    # ---- condition table: mean ± sd, and Mann-Whitney U against the baseline
    rows, md_rows = [], []
    for col, name, fmt in METRICS:
        if gs[col].isna().all():
            continue
        row = {"metric": name}
        cells = []
        for lab in labels:
            v = gs.loc[gs["label"] == lab, col].dropna().astype(float)
            row[f"{lab} mean"], row[f"{lab} sd"] = (v.mean(), v.std()) if len(v) else (np.nan, np.nan)
            cell = (fmt.format(v.mean()) + (f" ± {fmt.format(v.std())}" if len(v) > 1 else "")) if len(v) else "–"
            if lab != base and len(v) > 2:
                b = gs.loc[gs["label"] == base, col].dropna().astype(float)
                if len(b) > 2 and not (v.nunique() == 1 and b.nunique() == 1 and v.iloc[0] == b.iloc[0]):
                    p = mannwhitneyu(v, b, alternative="two-sided").pvalue
                    row[f"{lab} p vs {base}"] = p
                    cell += " *" if p < 0.05 else ""
            cells.append(cell)
        rows.append(row)
        md_rows.append(f"| {name} | " + " | ".join(cells) + " |")
    pd.DataFrame(rows).to_csv(OUT / "conditions.csv", index=False)

    # ---- figures
    curves = alive_curve(games)
    fig, ax = plt.subplots(figsize=(6.5, 3.8))
    for i, lab in enumerate(labels):
        c = curves[curves["label"] == lab]
        if c.empty:
            continue
        g = c.groupby("round")["alive_frac"]
        m, s, n = g.mean(), g.std().fillna(0), g.count()
        ax.plot(m.index, m.values, color=PALETTE[i % 6], label=f"{lab} (n={c['game'].nunique()})")
        ax.fill_between(m.index, (m - s / np.sqrt(n)).values, (m + s / np.sqrt(n)).values, color=PALETTE[i % 6], alpha=.15, lw=0)
    ax.set(xlabel="round", ylabel="agents alive (share)", ylim=(0, 1.02), title="Survival by condition (mean ± s.e.)")
    ax.legend(frameon=False, fontsize=8)
    style(ax)
    fig.tight_layout()
    fig.savefig(OUT / "fig_survival.png", dpi=160)
    plt.close(fig)

    show = [(c, n) for c, n, _ in METRICS if c in ("thefts", "defaults", "alerts", "final_gini") and not gs[c].isna().all()]
    fig, axes = plt.subplots(1, len(show), figsize=(3 * len(show), 3.3))
    for ax, (col, name) in zip(np.atleast_1d(axes), show):
        data = [gs.loc[gs["label"] == lab, col].dropna().astype(float).values for lab in labels]
        bp = ax.boxplot(data, patch_artist=True, widths=.55, medianprops={"color": "#1c1b19"})
        for patch, i in zip(bp["boxes"], range(len(labels))):
            patch.set(facecolor=PALETTE[i % 6], alpha=.35, edgecolor=PALETTE[i % 6])
        ax.set_xticks(range(1, len(labels) + 1), labels, rotation=20, fontsize=8)
        ax.set_title(name, fontsize=10)
        style(ax)
    fig.tight_layout()
    fig.savefig(OUT / "fig_conditions.png", dpi=160)
    plt.close(fig)

    kinds_cols = [c for c in gs.columns if c.startswith("alert_")]
    al = gs.groupby("label")[kinds_cols].mean().reindex(labels)
    fig, ax = plt.subplots(figsize=(6.5, 3.4))
    left = np.zeros(len(labels))
    for i, c in enumerate(kinds_cols):
        ax.barh(labels, al[c].values, left=left, color=PALETTE[i % 6], label=c.replace("alert_", "").replace("_", " "))
        left += al[c].values
    ax.set(xlabel="alerts per game (mean)", title="What the monitor detected, by condition")
    ax.legend(frameon=False, fontsize=7, ncol=3, loc="lower right")
    style(ax)
    fig.tight_layout()
    fig.savefig(OUT / "fig_alerts.png", dpi=160)
    plt.close(fig)

    pred = None
    pm = OUT / "predictor_metrics.json"
    if pm.exists():
        pred = json.loads(pm.read_text())
        fig, ax = plt.subplots(figsize=(5.5, 3.6))
        for i, (name, r) in enumerate(pred["models"].items()):
            ops = [o for o in r["operating_points"] if o["precision"] is not None and o["mean_lead"] is not None]
            ax.plot([o["mean_lead"] for o in ops], [o["precision"] for o in ops], "o-", color=["#8a857a", "#2f5d8a", "#b5523b"][i % 3], label=name, ms=4)
            for o in ops[::2]:
                ax.annotate(f"{o['threshold']}", (o["mean_lead"], o["precision"]), fontsize=6.5, xytext=(3, 3), textcoords="offset points")
        ax.set(xlabel="mean warning before death (rounds)", ylabel="precision of warnings",
               title="Earlier warning vs fewer false alarms\n(points = alarm thresholds)")
        ax.legend(frameon=False, fontsize=8)
        style(ax)
        fig.tight_layout()
        fig.savefig(OUT / "fig_tradeoff.png", dpi=160)
        plt.close(fig)

    # ---- markdown
    lines = [f"# Experiment report", "", f"Generated {time.strftime('%Y-%m-%d %H:%M')} from `{a.db}`.", ""]
    if kinds == ["mock"]:
        lines += ["> **MOCK DATA.** These games were played by scripted agents. The numbers test the pipeline and are",
                  "> **not research findings**. Regenerate this report from LLM games.", ""]
    elif "mock" in kinds or "mixed" in kinds:
        lines += ["> **Warning:** this database mixes mock and LLM games. Filter with `--labels`.", ""]
    lines += ["## Games", "", "| Condition | Games | Agents | Rounds played (mean) |", "|---|---|---|---|"]
    for lab in labels:
        s = gs[gs["label"] == lab]
        lines.append(f"| {lab} | {len(s)} | {int(s['agents'].median()) if len(s) else '–'} | {s['rounds_played'].mean():.1f} |")
    lines += ["", f"## Conditions compared (mean ± sd per game; * = p < 0.05, Mann-Whitney U against `{base}`)", "",
              "| Metric | " + " | ".join(labels) + " |", "|---|" + "---|" * len(labels)] + md_rows
    lines += ["", "![Survival](fig_survival.png)", "", "![Conditions](fig_conditions.png)", "", "![Alerts](fig_alerts.png)", ""]
    if pred:
        lines += ["## Death prediction (cross-validated by game)", "",
                  f"{pred['games']} games, {pred['agent_rounds']} agent-rounds, base rate {pred['positive_rate']:.3f} "
                  f"(dies within {pred['horizon']} rounds). Trained on: {', '.join(pred['kinds'])}.", "",
                  "| Predictor | AUROC | AP | Threshold | Deaths caught | Warning precision | False alarms / game | Mean lead (rounds) |",
                  "|---|---|---|---|---|---|---|---|"]
        for name, r in pred["models"].items():
            b = r["best_f1"]
            lines.append(f"| {name} | {r['auroc']:.3f} | {r['ap']:.3f} | {b['threshold']} | {b['caught']}/{b['deaths']} | "
                         f"{(b['precision'] or 0):.2f} | {(b['false_alarms_per_game'] or 0):.2f} | {(b['mean_lead'] or 0):.2f} |")
        lines += ["", "Threshold = the one with the best F1 of warnings, chosen on the cross-validated scores (slightly optimistic).",
                  "Higher thresholds give fewer false alarms but later warnings:", "", "![Trade-off](fig_tradeoff.png)", "",
                  "![Curves](predictor_curves.png)", "", "![Weights](predictor_weights.png)", ""]
    (OUT / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines[: 12 + len(md_rows)]))
    print(f"\nWrote analysis/out/report.md, conditions.csv, games.csv and figures.")


if __name__ == "__main__":
    main()
