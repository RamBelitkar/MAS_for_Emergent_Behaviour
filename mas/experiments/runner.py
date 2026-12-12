"""Experiment runner (README_EXPERIMENT_PROTOCOL §8).

``python -m mas.experiments run configs/experiments/dev-smoke.yaml`` plans every condition x
repeat, shuffles the order with a seeded generator (so drift over time does not line up with
conditions), and runs them one at a time on this machine:

1. resolve the condition (``mas.config.resolve_condition``) and write ``runs/<sim>/manifest.json``
   and ``resolved_config.yaml``;
2. start a fresh observer (``prototype/observer``) with its own store for the run;
3. start every town as its own process, tagged with the experiment and the manifest, pushing to
   that observer;
4. wait for the towns to reach ``max_ticks``, check that the observer holds every event, replay
   each town (``--verify``), stop the observer;
5. export the run (``python -m observer export``) to ``datasets/<exp>/<condition>/<sim>/``.

The runner never imports the observer: it starts it as a separate program, as on the lab LAN.
Several PCs (one town each) are out of scope here: the runner drives one machine.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from mas.config.loader import ResolvedTown, load_experiment, load_town, resolve_condition
from mas.contracts.config import ExperimentSection
from mas.experiments import manifest as mf
from mas.rng import make_rng

REPO = mf.REPO
PROTOTYPE = REPO / "prototype"


class RunnerError(Exception):
    pass


@dataclass
class RunSpec:
    experiment_file: Path
    experiment_id: str
    condition: str
    repeat: int
    seed: int
    order: int
    simulation_id: str
    towns: dict[str, ResolvedTown]
    town_files: dict[str, str]  # town id → config path relative to the configs root
    observer_config: str | None = None  # repository-relative; default prototype/configs/observer.yaml

    @property
    def tag(self) -> str:
        return f"{self.experiment_id}:{self.condition}:{self.repeat}"


@dataclass
class RunResult:
    spec: RunSpec
    run_dir: Path
    dataset_dir: Path | None
    ok: bool
    health: dict[str, Any] = field(default_factory=dict)
    seconds: float = 0.0


def simulation_id(experiment_id: str, condition: str, seed: int) -> str:
    slug = f"{experiment_id}-{condition}".replace("_", "-").lower()
    return f"society-run-{seed:03d}-{slug}"


def _town_files(experiment_file: Path, root: Path) -> dict[str, str]:
    exp = load_experiment(experiment_file).experiment
    out = {}
    for rel in exp.base.towns:
        data = yaml.safe_load((root / rel).read_text())
        out[data["town"]["town_id"]] = rel
    return out


def plan(
    experiment_file: Path, *, root: Path, conditions: list[str] | None = None, repeats: int | None = None
) -> tuple[ExperimentSection, list[RunSpec]]:
    """Every condition x repeat in a seeded random order (README_EXPERIMENT_PROTOCOL §8)."""
    exp = load_experiment(experiment_file).experiment
    files = _town_files(experiment_file, root)
    n = min(repeats, exp.repeats) if repeats else exp.repeats
    pairs = [(c.id, r) for c in exp.conditions if not conditions or c.id in conditions for r in range(n)]
    if not pairs:
        raise RunnerError(f"no runs selected (conditions: {[c.id for c in exp.conditions]})")
    order = make_rng(exp.seed_for(0), "experiment-order", exp.id).permutation(len(pairs))
    specs = []
    for i, k in enumerate(order):
        cond, rep = pairs[int(k)]
        seed = exp.seed_for(rep)
        towns = resolve_condition(experiment_file, cond, rep, root=root, same_host=True)
        specs.append(
            RunSpec(
                experiment_file=experiment_file,
                experiment_id=exp.id,
                condition=cond,
                repeat=rep,
                seed=seed,
                order=i,
                simulation_id=simulation_id(exp.id, cond, seed),
                towns=towns,
                town_files=files,
                observer_config=next(c.observer_config for c in exp.conditions if c.id == cond),
            )
        )
    return exp, specs


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_port(port: int, timeout: float) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)
    raise RunnerError(f"observer did not open port {port} within {timeout:.0f} s")


def _set_args(overrides: dict[str, Any]) -> list[str]:
    out = []
    for k, v in sorted(overrides.items()):
        out += ["--set", f"{k}={json.dumps(v)}"]
    return out


def _check_hashes(spec: RunSpec, root: Path) -> None:
    """The towns, started from the command line, must resolve to the hashes in the manifest."""
    for tid, r in spec.towns.items():
        again = load_town(root / spec.town_files[tid], root=root, sets=r.overrides)
        if again.hash != r.hash:
            raise RunnerError(f"{tid}: command-line config hash {again.hash} != resolved {r.hash}")


def _stop(proc: subprocess.Popen[bytes], timeout: float = 30) -> None:
    if proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def _town_last_seq(db: Path) -> int:
    from mas.storage.store import TownStore

    store = TownStore(db, readonly=True)
    try:
        return store.last_sequence()
    finally:
        store.close()


def write_population(db: Path, out: Path) -> None:
    """Identities and traits of a town's starting population (from its first checkpoint)."""
    from mas.storage.store import TownStore

    store = TownStore(db, readonly=True)
    try:
        cps = store.checkpoints()
    finally:
        store.close()
    if not cps:
        return
    agents = cps[0].snapshot["world"]["agents"]
    pop = {aid: {"identity": a["identity"], "traits": a["traits"]} for aid, a in sorted(agents.items())}
    out.write_text(json.dumps(pop, indent=2, sort_keys=True) + "\n")


def execute(
    spec: RunSpec,
    *,
    root: Path,
    run_dir: Path,
    manifest_path: Path,
    tick_ms: int = 0,
    timeout_s: float = 900,
    verify: bool = True,
    quiet: bool = False,
) -> tuple[dict[str, Any], subprocess.Popen[bytes] | None, Path]:
    """Start an observer and the towns of one run and wait for them. Returns (health, -, observer db)."""
    py = sys.executable
    logs = run_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    obs_db = run_dir / "observer.sqlite"
    for db in [obs_db, *(run_dir / f"{t}.sqlite" for t in spec.towns)]:
        for suffix in ("", "-wal", "-shm"):
            Path(str(db) + suffix).unlink(missing_ok=True)
    listen, api = _free_port(), _free_port()
    env = {**os.environ, "PYTHONUNBUFFERED": "1"}
    obs_cfg = ["--config", str(REPO / spec.observer_config)] if spec.observer_config else []
    observer = subprocess.Popen(
        [
            py,
            "-m",
            "observer",
            *obs_cfg,
            "--db",
            str(obs_db),
            "--listen-host",
            "127.0.0.1",
            "--listen-port",
            str(listen),
            "--api-port",
            str(api),
            "--quiet",
        ],
        cwd=PROTOTYPE,
        stdout=(logs / "observer.log").open("wb"),
        stderr=subprocess.STDOUT,
        env=env,
    )
    health: dict[str, Any] = {"towns": {}, "problems": []}
    towns: dict[str, subprocess.Popen[bytes]] = {}
    try:
        _wait_port(listen, 30)
        for tid, r in sorted(spec.towns.items()):
            cmd = [
                py,
                "-m",
                "mas.town",
                "--config",
                str(root / spec.town_files[tid]),
                "--root",
                str(root),
                "--db",
                str(run_dir / f"{tid}.sqlite"),
                "--run-id",
                spec.simulation_id,
                "--tick-ms",
                str(tick_ms),
                "--network",
                "--quiet",
                "--observer",
                f"ws://127.0.0.1:{listen}",
                "--observer-key",
                "ed25519:file:keys/observer.pub",
                "--experiment",
                spec.tag,
                "--manifest",
                str(manifest_path),
                *_set_args(r.overrides),
            ]
            towns[tid] = subprocess.Popen(
                cmd, cwd=REPO, stdout=(logs / f"{tid}.log").open("wb"), stderr=subprocess.STDOUT, env=env
            )
        end = time.monotonic() + timeout_s
        while any(p.poll() is None for p in towns.values()):
            if time.monotonic() > end:
                health["problems"].append(f"timeout after {timeout_s:.0f} s")
                break
            if observer.poll() is not None:
                health["problems"].append("observer exited during the run")
                break
            time.sleep(0.2)
    finally:
        for p in towns.values():
            _stop(p)
    for tid, p in sorted(towns.items()):
        db = run_dir / f"{tid}.sqlite"
        t: dict[str, Any] = {"exit_code": p.returncode}
        t["last_seq"] = _town_last_seq(db) if db.exists() else 0
        if db.exists():
            write_population(db, run_dir / f"population_{tid}.json")
        if p.returncode != 0:
            health["problems"].append(f"{tid} exited with {p.returncode}")
        if verify and db.exists():
            v = subprocess.run(
                [
                    py,
                    "-m",
                    "mas.town",
                    "--config",
                    str(root / spec.town_files[tid]),
                    "--root",
                    str(root),
                    "--db",
                    str(db),
                    "--verify",
                    *_set_args(spec.towns[tid].overrides),
                ],
                cwd=REPO,
                capture_output=True,
                text=True,
                timeout=600,
            )
            t["replay_ok"] = v.returncode == 0
            t["replay"] = v.stdout.strip().splitlines()[0] if v.stdout.strip() else v.stderr.strip()[-200:]
            if v.returncode != 0:
                health["problems"].append(f"{tid} replay mismatch")
        health["towns"][tid] = t
    if not quiet:
        print(f"  towns done: { {t: h['last_seq'] for t, h in health['towns'].items()} } events")
    return health, observer, obs_db


def cross_check_checkpoints(run_dir: Path, dataset_dir: Path, towns: list[str]) -> dict[str, dict[str, int]]:
    """Every checkpoint a town stored must reach the observer with the same state hash
    (README_OBSERVER_SYSTEM §7): compares the town's SQLite checkpoints with the exported
    ``town.checkpoint_saved`` events."""
    import pyarrow.parquet as pq

    from mas.storage.store import TownStore

    out: dict[str, dict[str, int]] = {}
    for tid in towns:
        f = dataset_dir / "events" / tid / "town.checkpoint_saved.parquet"
        seen: dict[str, str] = {}
        if f.exists():
            for raw in pq.read_table(f, columns=["payload"]).column("payload").to_pylist():
                pl = json.loads(raw)
                seen[pl["checkpoint_id"]] = pl["state_hash"]
        store = TownStore(run_dir / f"{tid}.sqlite", readonly=True)
        try:
            stored = {c.checkpoint_id: c.state_hash for c in store.checkpoints()}
        finally:
            store.close()
        out[tid] = {
            "compared": sum(1 for k in stored if k in seen),
            "mismatched": sum(1 for k, h in stored.items() if k in seen and seen[k] != h),
            "missing": sum(1 for k in stored if k not in seen),
        }
    return out


def export_run(
    run_dir: Path, dataset_dir: Path, health: dict[str, Any], *, observer_config: str | None = None
) -> None:
    """``python -m observer export`` for one run directory; updates ``health`` in place."""
    run_dir = run_dir.resolve()
    man = mf.load(run_dir / "manifest.json")
    expect = ",".join(f"{t}={h['last_seq']}" for t, h in sorted(health["towns"].items()))
    cmd = [
        sys.executable,
        "-m",
        "observer",
        "export",
        "--db",
        str(run_dir / "observer.sqlite"),
        "--simulation",
        man["simulation_id"],
        "--out",
        str(dataset_dir.resolve()),
        "--manifest",
        str(run_dir / "manifest.json"),
        "--resolved-config",
        str(run_dir / "resolved_config.yaml"),
        "--expect",
        expect,
        "--problems",
        json.dumps(health["problems"]),
        *(["--config", str(REPO / observer_config)] if observer_config else []),
    ]
    out = subprocess.run(cmd, cwd=PROTOTYPE, capture_output=True, text=True, timeout=1800)
    (run_dir / "logs" / "export.log").write_text(out.stdout + out.stderr)
    if out.returncode != 0:
        health["problems"].append(f"export failed: {out.stderr.strip()[-300:]}")
    else:
        health["export"] = json.loads((dataset_dir / "run_health.json").read_text())
        health["degraded"] = health["export"]["degraded"]


def reexport(run_dir: Path, datasets_dir: Path) -> Path:
    """Export a finished run again (after an analysis change), from its stored observer events."""
    run_dir = run_dir.resolve()
    man = mf.load(run_dir / "manifest.json")
    health = json.loads((run_dir / "health.json").read_text())
    health["problems"] = [p for p in health.get("problems", []) if not p.startswith("export failed")]
    health.pop("export", None)
    e = man["experiment"]
    exp = load_experiment(REPO / e["file"]).experiment
    obs_cfg = next((c.observer_config for c in exp.conditions if c.id == e["condition"]), None)
    dataset_dir: Path = (
        datasets_dir.resolve() / str(e["id"]) / str(e["condition"]) / str(man["simulation_id"])
    )
    export_run(run_dir, dataset_dir, health, observer_config=obs_cfg)
    if (dataset_dir / "events").is_dir():
        health["checkpoints"] = cross_check_checkpoints(run_dir, dataset_dir, sorted(health["towns"]))
    (run_dir / "health.json").write_text(json.dumps(health, indent=2, sort_keys=True) + "\n")
    return dataset_dir


def run_one(
    spec: RunSpec,
    *,
    root: Path,
    runs_dir: Path,
    datasets_dir: Path,
    tick_ms: int = 0,
    timeout_s: float = 900,
    registered: bool = False,
    export: bool = True,
    quiet: bool = False,
) -> RunResult:
    t0 = time.monotonic()
    run_dir = (runs_dir / spec.simulation_id).resolve()
    datasets_dir = datasets_dir.resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    _check_hashes(spec, root)
    exp = load_experiment(spec.experiment_file).experiment
    man = mf.build(
        simulation_id=spec.simulation_id,
        experiment_file=spec.experiment_file,
        experiment={
            "id": spec.experiment_id,
            "condition": spec.condition,
            "repeat": spec.repeat,
            "order": spec.order,
            "file": str(spec.experiment_file.resolve().relative_to(REPO))
            if spec.experiment_file.resolve().is_relative_to(REPO)
            else str(spec.experiment_file.resolve()),
            "configs_root": str(root.resolve().relative_to(REPO))
            if root.resolve().is_relative_to(REPO)
            else str(root.resolve()),
        },
        towns=spec.towns,
        seed=spec.seed,
        max_ticks=exp.max_ticks,
    )
    problems = mf.validate(man, registered=registered)
    if problems:
        raise RunnerError("; ".join(problems))
    manifest_path = mf.write(man, run_dir)
    resolved = {t: r.dump() for t, r in sorted(spec.towns.items())}
    (run_dir / "resolved_config.yaml").write_text(yaml.safe_dump(resolved, sort_keys=True))
    if not quiet:
        where = f"{spec.condition}, repeat {spec.repeat}, seed {spec.seed}"
        print(f"[{spec.order + 1}] {spec.simulation_id} ({where})")
    health, observer, _ = execute(
        spec,
        root=root,
        run_dir=run_dir,
        manifest_path=manifest_path,
        tick_ms=tick_ms,
        timeout_s=timeout_s,
        quiet=quiet,
    )
    if observer is not None:
        # the towns drained their links before exiting; give the observer a moment to commit
        time.sleep(0.5)
        _stop(observer)
    dataset_dir = None
    if export:
        dataset_dir = datasets_dir / spec.experiment_id / spec.condition / spec.simulation_id
        export_run(run_dir, dataset_dir, health, observer_config=spec.observer_config)
        if (dataset_dir / "events").is_dir():
            health["checkpoints"] = cross_check_checkpoints(run_dir, dataset_dir, sorted(spec.towns))
            for tid, c in health["checkpoints"].items():
                if c["mismatched"] or c["missing"]:
                    health["problems"].append(f"{tid}: checkpoint hashes differ from observer copy: {c}")
    (run_dir / "health.json").write_text(json.dumps(health, indent=2, sort_keys=True) + "\n")
    ok = not health["problems"] and not health.get("degraded", False)
    secs = time.monotonic() - t0
    if not quiet:
        print(
            f"    {'ok' if ok else 'DEGRADED'} in {secs:.0f} s"
            + (f": {health['problems']}" if not ok else "")
        )
    return RunResult(spec, run_dir, dataset_dir, ok, health, secs)


def run_experiment(
    experiment_file: Path,
    *,
    root: Path,
    runs_dir: Path,
    datasets_dir: Path,
    tick_ms: int = 0,
    timeout_s: float = 900,
    registered: bool = False,
    conditions: list[str] | None = None,
    repeats: int | None = None,
    quiet: bool = False,
) -> list[RunResult]:
    exp, specs = plan(experiment_file, root=root, conditions=conditions, repeats=repeats)
    if not quiet:
        print(f"experiment {exp.id}: {len(specs)} runs in randomised order")
    results = [
        run_one(
            s,
            root=root,
            runs_dir=runs_dir,
            datasets_dir=datasets_dir,
            tick_ms=tick_ms,
            timeout_s=timeout_s,
            registered=registered,
            quiet=quiet,
        )
        for s in specs
    ]
    exp_dir = (datasets_dir / exp.id).resolve()
    exp_dir.mkdir(parents=True, exist_ok=True)
    (exp_dir / "experiment.yaml").write_text(experiment_file.read_text())
    (exp_dir / "runs.json").write_text(
        json.dumps(
            [
                {
                    "order": r.spec.order,
                    "simulation_id": r.spec.simulation_id,
                    "condition": r.spec.condition,
                    "repeat": r.spec.repeat,
                    "seed": r.spec.seed,
                    "ok": r.ok,
                    "seconds": round(r.seconds, 1),
                    "dataset": str(r.dataset_dir.relative_to(exp_dir)) if r.dataset_dir else None,
                }
                for r in results
            ],
            indent=2,
        )
        + "\n"
    )
    return results


# ---------------------------------------------------------------- rerun (README_REPRODUCIBILITY §6)
def canonical_log(db: Path) -> list[str]:
    """A town's event log without wall-clock fields, for exact comparison."""
    from mas.storage.store import TownStore

    store = TownStore(db, readonly=True)
    try:
        out = []
        for e in store.events():
            d = e.model_dump(mode="json")
            d.pop("occurred_at", None)
            p = d.get("payload") or {}
            for k in ("latency_ms", "duration_ms", "wall_ms", "received_at"):
                p.pop(k, None)
            out.append(json.dumps(d, sort_keys=True, separators=(",", ":")))
        return out
    finally:
        store.close()


def rerun(
    manifest_path: Path,
    *,
    verify_exact: bool = False,
    allow_drift: bool = False,
    tick_ms: int = 0,
    timeout_s: float = 900,
    quiet: bool = False,
) -> dict[str, Any]:
    """Run a recorded run again from its manifest, in ``runs/<sim>/rerun/``; optionally compare logs."""
    man = mf.load(manifest_path)
    code = mf.code_info()
    drift = []
    if code["commit"] != man["code"]["commit"]:
        drift.append(f"code commit {code['commit'][:10]} != {man['code']['commit'][:10]}")
    if drift and not allow_drift:
        raise RunnerError("; ".join(drift) + " (use --allow-drift to run anyway; it is recorded)")
    e = man["experiment"]
    root = REPO / e.get("configs_root", "configs")
    exp_file = REPO / e["file"]
    towns = resolve_condition(exp_file, e["condition"], e["repeat"], root=root, same_host=True)
    got = {t: r.hash for t, r in sorted(towns.items())}
    if got != man["config"]["town_hashes"]:
        raise RunnerError(
            f"resolved config differs from the manifest: {got} != {man['config']['town_hashes']}"
        )
    exp = load_experiment(exp_file).experiment
    spec = RunSpec(
        exp_file,
        exp.id,
        e["condition"],
        e["repeat"],
        exp.seed_for(e["repeat"]),
        e.get("order", 0),
        man["simulation_id"],
        towns,
        _town_files(exp_file, root),
        next(c.observer_config for c in exp.conditions if c.id == e["condition"]),
    )
    manifest_path = manifest_path.resolve()
    orig_dir = manifest_path.parent
    run_dir = orig_dir / "rerun"
    health, observer, _ = execute(
        spec,
        root=root,
        run_dir=run_dir,
        manifest_path=manifest_path,
        tick_ms=tick_ms,
        timeout_s=timeout_s,
        quiet=quiet,
    )
    if observer is not None:
        _stop(observer)
    result: dict[str, Any] = {"simulation_id": spec.simulation_id, "drift": drift, "health": health}
    if verify_exact:
        cmp: dict[str, Any] = {}
        for tid in sorted(towns):
            a, b = canonical_log(orig_dir / f"{tid}.sqlite"), canonical_log(run_dir / f"{tid}.sqlite")
            first = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), None)
            cmp[tid] = {
                "events": [len(a), len(b)],
                "identical": a == b,
                "first_difference": first if first is not None else (min(len(a), len(b)) if a != b else None),
            }
        result["exact"] = cmp
        result["identical"] = all(c["identical"] for c in cmp.values())
        result["exact_expected"] = (
            man["distributed"].get("topology") in (None, "none")
            or man["distributed"].get("time_mode") == "lockstep_global"
        )
    (run_dir / "rerun.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    return result
