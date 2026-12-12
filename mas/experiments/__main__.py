"""Experiment harness CLI (README_EXPERIMENT_PROTOCOL §8, README_REPRODUCIBILITY §6).

    python -m mas.experiments review  configs/experiments/dev-smoke.yaml [--prompt-file F]
    python -m mas.experiments run     configs/experiments/dev-smoke.yaml [--registered]
    python -m mas.experiments report  datasets/dev-smoke
    python -m mas.experiments rerun   runs/<simulation_id>/manifest.json [--verify-exact]
    python -m mas.experiments compare datasets/dev-smoke/<cond>/<sim-a> datasets/dev-smoke/<cond>/<sim-b>
    python -m mas.experiments export  runs/<simulation_id> ...   (re-export after an analysis change)
    python -m mas.experiments manifest-check runs/<simulation_id>/manifest.json [--registered]

``run`` reviews the experiment first (and stops if the review fails), runs every condition x
repeat in randomised order, exports each run, writes the dataset card and the report.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from mas.experiments import manifest as mf


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m mas.experiments",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    rv = sub.add_parser("review", help="automated prompt and config review")
    rv.add_argument("experiment")
    rv.add_argument("--root", default="configs")
    rv.add_argument("--prompt-file", action="append", default=[], help="extra prompt text to scan")

    run = sub.add_parser("run", help="run every condition x repeat, export, card, report")
    run.add_argument("experiment")
    run.add_argument("--root", default="configs")
    run.add_argument("--runs-dir", default="runs")
    run.add_argument("--datasets-dir", default="datasets")
    run.add_argument("--tick-ms", type=int, default=0, help="minimum ms per tick (0: as fast as possible)")
    run.add_argument("--timeout", type=float, default=900, help="seconds per run before it is stopped")
    run.add_argument("--registered", action="store_true", help="refuse uncommitted code and unpinned models")
    run.add_argument("--condition", action="append", help="only these conditions")
    run.add_argument("--repeats", type=int, help="only the first N repeats")
    run.add_argument("--skip-review", action="store_true")

    rep = sub.add_parser("report", help="report from an exported experiment directory")
    rep.add_argument("dataset")

    rr = sub.add_parser("rerun", help="run a recorded run again from its manifest")
    rr.add_argument("manifest")
    rr.add_argument("--verify-exact", action="store_true", help="compare the towns' event logs")
    rr.add_argument("--allow-drift", action="store_true", help="run even if the code commit differs")
    rr.add_argument("--timeout", type=float, default=900)

    cp = sub.add_parser("compare", help="compare the run-level metrics of exported runs")
    cp.add_argument("runs", nargs="+")

    ex = sub.add_parser("export", help="export finished runs again (after an analysis change)")
    ex.add_argument("run_dirs", nargs="+", help="runs/<simulation_id> directories")
    ex.add_argument("--datasets-dir", default="datasets")

    mc = sub.add_parser("manifest-check", help="validate a run manifest")
    mc.add_argument("manifest")
    mc.add_argument("--registered", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "review":
        from mas.experiments.review import format_report, review

        r = review(
            Path(args.experiment), root=Path(args.root), prompt_files=[Path(p) for p in args.prompt_file]
        )
        print(format_report(r))
        return 0 if r.ok else 1

    if args.cmd == "run":
        from mas.config.loader import load_experiment
        from mas.datasets import card
        from mas.experiments import report
        from mas.experiments.review import format_report, review
        from mas.experiments.runner import RunnerError, run_experiment

        exp_file = Path(args.experiment)
        if not args.skip_review:
            r = review(exp_file, root=Path(args.root))
            print(format_report(r))
            if not r.ok:
                print("review failed: fix the findings (or --skip-review for development)", file=sys.stderr)
                return 1
        try:
            results = run_experiment(
                exp_file,
                root=Path(args.root),
                runs_dir=Path(args.runs_dir),
                datasets_dir=Path(args.datasets_dir),
                tick_ms=args.tick_ms,
                timeout_s=args.timeout,
                registered=args.registered,
                conditions=args.condition,
                repeats=args.repeats,
            )
        except RunnerError as exc:
            print(exc, file=sys.stderr)
            return 2
        exp_dir = Path(args.datasets_dir) / load_experiment(exp_file).experiment.id
        print("dataset card:", card.write(exp_dir))
        print("report:", report.write(exp_dir))
        bad = [r.spec.simulation_id for r in results if not r.ok]
        print(f"{len(results) - len(bad)}/{len(results)} runs ok" + (f"; degraded: {bad}" if bad else ""))
        return 0 if not bad else 1

    if args.cmd == "report":
        from mas.datasets import card
        from mas.experiments import report

        d = Path(args.dataset)
        print(card.write(d))
        print(report.write(d))
        return 0

    if args.cmd == "rerun":
        from mas.experiments.runner import RunnerError, rerun

        try:
            res = rerun(
                Path(args.manifest),
                verify_exact=args.verify_exact,
                allow_drift=args.allow_drift,
                timeout_s=args.timeout,
            )
        except RunnerError as exc:
            print(exc, file=sys.stderr)
            return 2
        print(json.dumps({k: v for k, v in res.items() if k != "health"}, indent=2))
        if args.verify_exact:
            if res["identical"]:
                print("event logs identical (apart from wall-clock fields)")
                return 0
            print(
                "event logs differ"
                + ("" if res["exact_expected"] else " (expected: towns were connected and free-running)")
            )
            return 1 if res["exact_expected"] else 0
        return 0

    if args.cmd == "compare":
        import pyarrow.parquet as pq

        from mas.experiments.report import DESCRIPTIVE, run_values

        rows = {}
        for d in map(Path, args.runs):
            man = json.loads((d / "manifest.json").read_text())
            warm = int((man.get("observer") or {}).get("metrics_window_ticks", 50))
            rows[man["simulation_id"]] = run_values(
                pq.read_table(d / "metrics.parquet").to_pylist(), [*DESCRIPTIVE, "cross_town_tie_share"], warm
            )
        names = list(next(iter(rows.values())))
        print("metric".ljust(24) + "".join(s[-28:].rjust(30) for s in rows))
        for n in names:
            print(
                n.ljust(24)
                + "".join(("-" if v[n] is None else f"{v[n]:.4f}").rjust(30) for v in rows.values())
            )
        return 0

    if args.cmd == "export":
        from mas.experiments.runner import reexport

        for d in args.run_dirs:
            print(reexport(Path(d), Path(args.datasets_dir)))
        return 0

    if args.cmd == "manifest-check":
        problems = mf.validate(mf.load(Path(args.manifest)), registered=args.registered)
        for p in problems:
            print("FAIL", p)
        if not problems:
            print("manifest ok")
        return 0 if not problems else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
