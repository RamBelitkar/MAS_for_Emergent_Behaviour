"""Experiment report from exported data alone (README_EXPERIMENT_PROTOCOL §6, §10).

``python -m mas.experiments report datasets/<experiment_id>`` reads only the exported files
(``experiment.yaml``, each run's ``manifest.json``, ``run_health.json``, ``metrics.parquet``,
``patterns.parquet``) and writes ``REPORT.md``, ``run_summary.csv`` and ``results.json``.

Run-level value of a metric: the mean over the run's society-scope windows after the first full
window (warm-up), or over all town-scope windows when the metric has no society value.
"""

from __future__ import annotations

import csv
import json
import math
from collections import Counter, defaultdict
from dataclasses import asdict
from itertools import combinations
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import yaml

from mas.datasets.verify import run_dirs, verify_run
from mas.experiments.stats import Comparison, compare, with_holm

DESCRIPTIVE = [
    "cooperation_rate",
    "reciprocity",
    "gini_wealth",
    "top1_share",
    "trades",
    "messages",
    "thefts",
    "strategy_entropy",
    "dol_index",
    "mean_health",
    "agents_down",
    "density",
    "clustering",
]


def _num(v: Any) -> float | None:
    if v is None or isinstance(v, (str, bool)):
        return None
    f = float(v)
    return None if math.isnan(f) else f


def run_values(metrics: list[dict[str, Any]], names: list[str], warmup: int) -> dict[str, float | None]:
    society = [r for r in metrics if r.get("scope") == "society" and r["tick"] > warmup]
    towns = [r for r in metrics if r.get("scope") != "society" and r["tick"] > warmup]
    out: dict[str, float | None] = {}
    for n in names:
        vals = [v for r in society if (v := _num(r.get(n))) is not None]
        if not vals:
            vals = [v for r in towns if (v := _num(r.get(n))) is not None]
        out[n] = sum(vals) / len(vals) if vals else None
    return out


def load(exp_dir: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    exp = (yaml.safe_load((exp_dir / "experiment.yaml").read_text()) or {})["experiment"]
    runs = []
    for d in run_dirs(exp_dir):
        man = json.loads((d / "manifest.json").read_text())
        health = json.loads((d / "run_health.json").read_text())
        metrics = pq.read_table(d / "metrics.parquet").to_pylist()
        patterns = (
            pq.read_table(d / "patterns.parquet").to_pylist() if (d / "patterns.parquet").exists() else []
        )
        warm = int((man.get("observer") or {}).get("metrics_window_ticks", 50))
        runs.append(
            {
                "dir": d,
                "simulation_id": man["simulation_id"],
                "condition": (man.get("experiment") or {}).get("condition"),
                "repeat": (man.get("experiment") or {}).get("repeat"),
                "seed": ((man.get("run") or {}).get("seeds") or {}).get("run"),
                "health": health,
                "metrics": metrics,
                "patterns": Counter(p.get("detector") for p in patterns),
                "warmup": warm,
                "integrity": verify_run(d, deep=False).ok,
            }
        )
    return exp, runs


def analyse(exp_dir: Path, *, seed: int = 0) -> dict[str, Any]:
    exp, runs = load(exp_dir)
    primary = list(exp.get("primary_metrics") or [])
    secondary = list(exp.get("secondary_metrics") or [])
    names = list(dict.fromkeys(primary + secondary + DESCRIPTIVE))
    excl = (exp.get("exclusion") or {}).get("degraded", True)
    for r in runs:
        r["values"] = run_values(r["metrics"], names, r["warmup"])
        r["excluded"] = bool(excl and r["health"].get("degraded")) or not r["integrity"]
    conds = [c["id"] for c in exp["conditions"]]
    vals: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for r in runs:
        if r["excluded"]:
            continue
        for n, v in r["values"].items():
            if v is not None:
                vals[n][r["condition"]].append(v)

    def family(metrics: list[str]) -> list[Comparison]:
        comps = [
            compare(m, a, vals[m][a], b, vals[m][b], seed=seed)
            for m in metrics
            for a, b in combinations(conds, 2)
        ]
        return with_holm(comps)

    return {
        "experiment": exp,
        "runs": runs,
        "conditions": conds,
        "primary": family(primary),
        "secondary": family(secondary),
        "descriptive": {n: {c: vals[n][c] for c in conds} for n in names},
    }


def _f(x: float | None, nd: int = 3) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "-"
    if isinstance(x, float) and math.isinf(x):
        return "∞" if x > 0 else "-∞"
    return f"{x:.{nd}f}"


def _p(x: float | None) -> str:
    if x is None:
        return "-"
    return "<0.001" if x < 0.001 else f"{x:.3f}"


def _table(comps: list[Comparison]) -> list[str]:
    lines = [
        "| Metric | Comparison | n | Mean A | Mean B | Diff (B-A) | 95% bootstrap CI | Hedges g "
        "| Welch p | Holm p | Mann-Whitney p |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for c in comps:
        lines.append(
            f"| {c.metric} | {c.a} → {c.b} | {c.n_a}/{c.n_b} | {_f(c.mean_a)} | {_f(c.mean_b)} | "
            f"{_f(c.diff)} | [{_f(c.ci_low)}, {_f(c.ci_high)}] | {_f(c.hedges_g, 2)} | {_p(c.welch_p)} | "
            f"{_p(c.p_holm)} | {_p(c.mw_p)} |"
        )
    return lines


def render(res: dict[str, Any]) -> str:
    exp, runs, conds = res["experiment"], res["runs"], res["conditions"]
    used = [r for r in runs if not r["excluded"]]
    lines = [
        f"# Report: {exp['id']}",
        "",
        f"**{exp.get('title', '')}**",
        "",
        "Generated by `python -m mas.experiments report` from the exported dataset only "
        "(manifests, run health, metrics and patterns Parquet files).",
        "",
        "## Design",
        "",
        f"- Hypotheses: {', '.join(exp.get('hypotheses') or []) or 'none declared'}",
        "- Conditions: "
        + ", ".join(f"`{c['id']}` {json.dumps(c.get('overrides', {}))}" for c in exp["conditions"]),
        f"- Repeats per condition: {exp.get('repeats')}; max ticks: {exp.get('max_ticks')}; "
        f"runs found: {len(runs)}; analysed: {len(used)}; excluded: {len(runs) - len(used)}",
        f"- Primary metrics: {', '.join(exp.get('primary_metrics') or []) or 'none'}",
        "- Unit of analysis: the run. Run value = mean of the society-scope windows after warm-up. "
        "Tests: Welch t (primary), Mann-Whitney U (robustness); bootstrap CI of the difference in means "
        "(10 000 resamples, seeded); Holm correction within each family.",
        "",
        "## Primary analysis (pre-registered)",
        "",
        *_table(res["primary"]),
        "",
    ]
    if res["secondary"]:
        lines += ["## Secondary metrics", "", *_table(res["secondary"]), ""]
    lines += [
        "## Descriptive (exploratory)",
        "",
        "| Metric | " + " | ".join(f"{c} mean ± sd (n)" for c in conds) + " |",
        "|---|" + "---|" * len(conds),
    ]
    for n, by in res["descriptive"].items():
        cells = []
        for c in conds:
            xs = by[c]
            if not xs:
                cells.append("-")
                continue
            m = sum(xs) / len(xs)
            sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1)) if len(xs) > 1 else 0.0
            cells.append(f"{m:.3f} ± {sd:.3f} ({len(xs)})")
        lines.append(f"| {n} | " + " | ".join(cells) + " |")
    det = sorted({d for r in runs for d in r["patterns"]})
    lines += [
        "",
        "## Detector reports per run (exploratory)",
        "",
        "| Run | Condition | " + " | ".join(det) + " |",
        "|---|---|" + "---|" * len(det),
    ]
    for r in sorted(runs, key=lambda r: (r["condition"], r["repeat"])):
        lines.append(
            f"| {r['simulation_id']} | {r['condition']} | "
            + " | ".join(str(r["patterns"].get(d, 0)) for d in det)
            + " |"
        )
    lines += [
        "",
        "## Run health",
        "",
        "| Run | Condition | Repeat | Seed | Events | Missing | Invalid output rate | Integrity "
        "| Degraded | Used |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in sorted(runs, key=lambda r: (r["condition"], r["repeat"])):
        h = r["health"]
        missing = sum(max(0, t.get("missing") or 0) for t in h.get("towns", {}).values())
        lines.append(
            f"| {r['simulation_id']} | {r['condition']} | {r['repeat']} | {r['seed']} | {h.get('events')} | "
            f"{missing} | {h.get('invalid_output_rate')} | {'ok' if r['integrity'] else 'FAILED'} | "
            f"{'yes: ' + '; '.join(h.get('degraded_reasons', [])) if h.get('degraded') else 'no'} | "
            f"{'no' if r['excluded'] else 'yes'} |"
        )
    lines += [
        "",
        "## Notes",
        "",
        "- With few repeats per condition the tests have little power; the pilot's purpose is to check the "
        "pipeline and estimate variance for choosing the number of repeats (README_EXPERIMENT_PROTOCOL §6).",
        "- Exploratory sections are not corrected for multiple comparisons and are labelled as such.",
        "",
    ]
    return "\n".join(lines)


def write(exp_dir: Path, *, seed: int = 0) -> Path:
    res = analyse(exp_dir, seed=seed)
    path = exp_dir / "REPORT.md"
    path.write_text(render(res))
    names = list(res["descriptive"])
    with (exp_dir / "run_summary.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["simulation_id", "condition", "repeat", "seed", "excluded", *names])
        for r in sorted(res["runs"], key=lambda r: (r["condition"], r["repeat"])):
            w.writerow(
                [
                    r["simulation_id"],
                    r["condition"],
                    r["repeat"],
                    r["seed"],
                    r["excluded"],
                    *(r["values"].get(n) for n in names),
                ]
            )
    (exp_dir / "results.json").write_text(
        json.dumps(
            {
                "experiment_id": res["experiment"]["id"],
                "primary": [asdict(c) for c in res["primary"]],
                "secondary": [asdict(c) for c in res["secondary"]],
                "runs": [
                    {k: r[k] for k in ("simulation_id", "condition", "repeat", "seed", "excluded", "values")}
                    for r in res["runs"]
                ],
            },
            indent=2,
            default=str,
        )
        + "\n"
    )
    return path
