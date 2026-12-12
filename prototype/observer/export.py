"""Dataset export and re-import (README_DATA_COLLECTION §5, §8).

``python -m observer export --db runs/<sim>/observer.sqlite --simulation <sim> --out <dir>``
recomputes every observer output from the stored events (same code as live), then writes::

    <dir>/manifest.json            run manifest + SHA-256 of every exported file
    <dir>/resolved_config.yaml     the towns' resolved configs (from the runner)
    <dir>/population_<town>.json   identities and traits (from the runner)
    <dir>/events/<town>/<event_type>.parquet
    <dir>/tables/{agents,messages,trades,beliefs,institutions,votes,model_calls,interventions}.parquet
    <dir>/metrics.parquet  patterns.parquet  predictions.parquet  system_metrics.parquet
    <dir>/run_health.json
    <dir>/csv/*.csv                CSV copies of the tables and observer outputs
    <datasets>/schema/<table>.schema.json

Every event row keeps the full envelope as JSON, so ``python -m observer import <dir> --db new.sqlite``
rebuilds an observer store from the dataset alone and recomputes the same outputs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

from . import detectors
from .config import ObserverConfig
from .monitor import Monitor
from .predictor import MODEL_ID
from .store import ObserverStore

EXPORT_VERSION = 1
HERE = Path(__file__).resolve().parent.parent

TABLES: dict[str, tuple[str, ...]] = {
    "agents": ("agent.spawned",),
    "messages": ("communication.message_sent",),
    "trades": ("trade.committed",),
    "beliefs": ("agent.belief_updated",),
    "institutions": (
        "institution.proposed",
        "institution.founded",
        "institution.dissolved",
        "institution.member_joined",
        "institution.member_left",
        "institution.member_expelled",
        "institution.amended",
    ),
    "votes": ("governance.vote_cast",),
    "model_calls": ("model.call_completed",),
    "interventions": ("mitigation.intervention_applied",),
}
PREDICTION_KINDS = ("prediction", "prediction_scored", "attribution")


def _cell(v: Any) -> Any:
    """Scalars stay; lists and dicts become JSON text (one type per column)."""
    if isinstance(v, (dict, list)):
        return json.dumps(v, sort_keys=True, separators=(",", ":"))
    return v


def _base(e: dict[str, Any]) -> dict[str, Any]:
    exp = e.get("experiment") or {}
    actor = e.get("actor") or {}
    subject = e.get("subject") or {}
    return {
        "simulation_id": e["simulation_id"],
        "town_id": e["source_town_id"],
        "town_sequence": e["town_sequence"],
        "event_id": e["event_id"],
        "lamport": e["lamport"],
        "tick": e["simulation_tick"],
        "round": e["round"],
        "event_type": e["event_type"],
        "actor_kind": actor.get("kind"),
        "actor_id": actor.get("id"),
        "subject_kind": subject.get("kind"),
        "subject_id": subject.get("id"),
        "correlation_id": e.get("correlation_id"),
        "experiment_id": exp.get("experiment_id"),
        "condition_id": exp.get("condition_id"),
        "repeat": exp.get("repeat"),
    }


def _table(rows: list[dict[str, Any]]) -> pa.Table:
    """Rows with possibly different keys → one table; every column has one type (else text)."""
    cols: dict[str, None] = {}
    for r in rows:
        for k in r:
            cols.setdefault(k, None)
    data: dict[str, list[Any]] = {k: [_cell(r.get(k)) for r in rows] for k in cols}
    arrays = {}
    for k, vals in data.items():
        try:
            arrays[k] = pa.array(vals)
        except (pa.ArrowInvalid, pa.ArrowTypeError):
            arrays[k] = pa.array([None if v is None else str(v) for v in vals], type=pa.string())
    return pa.table(arrays)


def _write(table: pa.Table, path: Path, csv_dir: Path | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, path, compression="zstd")
    if csv_dir is not None:
        csv_dir.mkdir(parents=True, exist_ok=True)
        pacsv.write_csv(table, csv_dir / (path.stem + ".csv"))


def _schema(name: str, table: pa.Table) -> dict[str, Any]:
    def jtype(t: pa.DataType) -> Any:
        if pa.types.is_integer(t):
            return ["integer", "null"]
        if pa.types.is_floating(t):
            return ["number", "null"]
        if pa.types.is_boolean(t):
            return ["boolean", "null"]
        if pa.types.is_null(t):
            return "null"
        return ["string", "null"]

    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": name,
        "description": f"One row of {name}.parquet (export version {EXPORT_VERSION}). "
        "Nested values are JSON text.",
        "type": "object",
        "properties": {f.name: {"type": jtype(f.type)} for f in table.schema},
    }


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def _flatten_payload(e: dict[str, Any]) -> dict[str, Any]:
    row = _base(e)
    for k, v in (e.get("payload") or {}).items():
        if k == "identity" and isinstance(v, dict):
            row.update(v)
        else:
            row[k] = v
    return row


def health(
    store: ObserverStore, sim: str, expect: dict[str, int], problems: list[str], invalid_over: float
) -> dict[str, Any]:
    towns = {t["town_id"]: t for t in store.towns(sim)}
    per = {}
    missing_total = 0
    for tid in sorted(set(towns) | set(expect)):
        got = store.db.execute(
            "SELECT COUNT(*), MAX(town_sequence) FROM events WHERE simulation_id=? AND town_id=?", (sim, tid)
        ).fetchone()
        n, last = int(got[0] or 0), int(got[1] or 0)
        exp_last = expect.get(tid)
        missing = (exp_last - n) if exp_last is not None else 0
        missing_total += max(0, missing)
        per[tid] = {
            "events": n,
            "last_seq": last,
            "expected_last_seq": exp_last,
            "missing": missing,
            "gaps": towns.get(tid, {}).get("gaps", 0),
            "batches": towns.get(tid, {}).get("batches", 0),
        }
    counts = dict(
        store.db.execute(
            "SELECT event_type, COUNT(*) FROM events WHERE simulation_id=? GROUP BY event_type", (sim,)
        ).fetchall()
    )
    proposed = counts.get("agent.decision_proposed", 0)
    invalid = counts.get("agent.decision_invalid", 0)
    rate = invalid / (proposed + invalid) if proposed + invalid else 0.0
    lost = counts.get("agent.decision_lost", 0)
    faults = {
        k: v for k, v in counts.items() if k.startswith("network.") and k != "network.envelope_delivered"
    }
    degraded = bool(problems) or missing_total > 0 or rate > invalid_over
    return {
        "simulation_id": sim,
        "towns": per,
        "events": sum(counts.values()),
        "invalid_output_rate": round(rate, 4),
        "decisions_lost": lost,
        "network_events": faults,
        "problems": problems,
        "degraded": degraded,
        "degraded_reasons": [
            *problems,
            *([f"{missing_total} events missing at the observer"] if missing_total else []),
            *([f"invalid output rate {rate:.3f} > {invalid_over}"] if rate > invalid_over else []),
        ],
    }


def export(
    store: ObserverStore,
    cfg: ObserverConfig,
    sim: str,
    out: Path,
    *,
    manifest: dict[str, Any] | None = None,
    resolved_config: Path | None = None,
    populations: list[Path] | None = None,
    expect: dict[str, int] | None = None,
    problems: list[str] | None = None,
    schema_dir: Path | None = None,
) -> dict[str, Any]:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    csv_dir = out / "csv"
    mon = Monitor(cfg, store)
    mon.rebuild(sim)
    events = store.all_events(sim)
    written: dict[str, pa.Table] = {}

    # events, one file per town and type, with the full envelope for re-import
    by: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for e in events:
        by[(e["source_town_id"], e["event_type"])].append(e)
    for (town, et), evs in sorted(by.items()):
        rows = [
            {**_base(e), "payload": e.get("payload") or {}, "envelope": json.dumps(e, separators=(",", ":"))}
            for e in sorted(evs, key=lambda x: x["town_sequence"])
        ]
        _write(_table(rows), out / "events" / town / f"{et}.parquet")

    # convenience tables (payload fields as columns)
    pops: dict[str, dict[str, Any]] = {}
    for p in populations or []:
        pops.update(json.loads(p.read_text()))
        shutil.copy(p, out / p.name)
    for name, types in TABLES.items():
        rows = [_flatten_payload(e) for e in events if e["event_type"] in types]
        if name == "agents":
            for r in rows:
                traits = (pops.get(r.get("agent_id") or "") or {}).get("traits") or {}
                r.update({f"trait_{k}": v for k, v in sorted(traits.items())})
        if name == "trades":
            for r in rows:
                parties = sorted(
                    {
                        str(t.get(k, "")).split(":", 1)[-1]
                        for t in r.get("transfers") or []
                        for k in ("from_id", "to_id")
                    }
                )
                r["parties"] = parties
        t = _table(rows) if rows else pa.table({k: pa.array([], pa.string()) for k in _base(events[0])})
        written[f"tables/{name}"] = t
        _write(t, out / "tables" / f"{name}.parquet", csv_dir)

    # observer outputs
    def outs(kinds: tuple[str, ...]) -> list[dict[str, Any]]:
        rows = []
        for k in kinds:
            for o in store.outputs(sim, k, limit=10**9):
                o = dict(o)
                o.pop("id", None)
                rows.append({"kind": k, "simulation_id": sim, **o})
        return rows

    metric_rows = []
    for o in store.outputs(sim, "metrics", limit=10**9):
        metric_rows.append(
            {
                "simulation_id": sim,
                "tick": o["tick"],
                "scope": o["scope"],
                "town_id": o["town_id"],
                **o["metrics"],
            }
        )
    others = {
        "metrics": metric_rows,
        "patterns": outs(("pattern",)),
        "predictions": outs(PREDICTION_KINDS),
        "recommendations": outs(("recommendation",)),
        "system_metrics": [],
    }
    for name, rows in others.items():
        t = (
            _table(rows)
            if rows
            else pa.table({"simulation_id": pa.array([], pa.string()), "tick": pa.array([], pa.int64())})
        )
        written[name] = t
        _write(t, out / f"{name}.parquet", csv_dir)

    if resolved_config is not None:
        shutil.copy(resolved_config, out / "resolved_config.yaml")
    exp = (manifest or {}).get("experiment") or {}
    th = cfg.thresholds.model_dump()
    rh = health(store, sim, expect or {}, problems or [], invalid_over=0.1)
    rh["summary"] = mon.summary(sim)["prediction"]
    (out / "run_health.json").write_text(json.dumps(rh, indent=2, sort_keys=True) + "\n")

    if schema_dir is not None:
        schema_dir.mkdir(parents=True, exist_ok=True)
        for name, t in written.items():
            if t.num_rows:
                (schema_dir / f"{name.split('/')[-1]}.schema.json").write_text(
                    json.dumps(_schema(name, t), indent=2) + "\n"
                )
    files = {
        str(p.relative_to(out)): _sha(p)
        for p in sorted(out.rglob("*"))
        if p.is_file() and p.name != "manifest.json"
    }
    man = {
        "export_version": EXPORT_VERSION,
        "simulation_id": sim,
        "experiment": exp,
        "exported_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "observer": {
            "detector_version": detectors.VERSION,
            "predictor_model": mon.model["model_id"] if mon.model else MODEL_ID,
            "metrics_window_ticks": cfg.metrics_window_ticks,
            "metrics_step_ticks": cfg.metrics_step_ticks,
            "prediction_horizon_ticks": cfg.prediction_horizon_ticks,
            "thresholds": th,
        },
        "run": manifest,
        "counts": {"events": len(events), "event_files": len(by), "metric_rows": len(metric_rows)},
        "files": files,
    }
    (out / "manifest.json").write_text(json.dumps(man, indent=2, sort_keys=True) + "\n")
    return rh


# ---------------------------------------------------------------- re-import
def read_events(dataset: Path) -> list[dict[str, Any]]:
    evs = []
    for f in sorted((dataset / "events").rglob("*.parquet")):
        evs += [json.loads(x) for x in pq.read_table(f, columns=["envelope"]).column("envelope").to_pylist()]
    return evs


def reimport(dataset: Path, store: ObserverStore, cfg: ObserverConfig) -> str:
    """Load a dataset's events into an (empty) observer store and recompute the outputs."""
    evs = read_events(dataset)
    if not evs:
        raise ValueError(f"{dataset}: no events")
    sim = str(evs[0]["simulation_id"])
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in evs:
        by[e["source_town_id"]].append(e)
    for town, es in by.items():
        store.add_events(sim, town, sorted(es, key=lambda x: x["town_sequence"]))
    Monitor(cfg, store).rebuild(sim)
    return sim


def metric_rows(store: ObserverStore, sim: str) -> list[dict[str, Any]]:
    return [
        {"tick": o["tick"], "scope": o["scope"], "town_id": o["town_id"], **o["metrics"]}
        for o in store.outputs(sim, "metrics", limit=10**9)
    ]


# ---------------------------------------------------------------- CLI
def _cfg(path: str | None) -> ObserverConfig:
    return ObserverConfig.load(path or HERE / "configs" / "observer.yaml")


def main_export(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m observer export", description=export.__doc__)
    ap.add_argument("--config")
    ap.add_argument("--db", required=True)
    ap.add_argument("--simulation", help="simulation id (default: the only run in the store)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--manifest", help="the run manifest written by the experiment runner")
    ap.add_argument("--resolved-config")
    ap.add_argument("--population", action="append", default=[], help="population_<town>.json (repeatable)")
    ap.add_argument("--expect", default="", help="town=last_seq,... as reported by the towns")
    ap.add_argument("--problems", default="[]", help="JSON list of problems seen by the runner")
    ap.add_argument("--schema-dir", help="default: <out>/../../../schema")
    args = ap.parse_args(argv)
    store = ObserverStore(args.db)
    runs = [r["simulation_id"] for r in store.runs()]
    sim = args.simulation or (runs[0] if len(runs) == 1 else None)
    if sim is None or sim not in runs:
        print(f"choose --simulation from {runs}", file=sys.stderr)
        return 2
    out = Path(args.out)
    man = json.loads(Path(args.manifest).read_text()) if args.manifest else None
    expect = {k: int(v) for k, v in (x.split("=") for x in args.expect.split(",") if x)}
    pops = list(args.population)
    if args.manifest and not pops:
        pops = sorted(str(p) for p in Path(args.manifest).parent.glob("population_*.json"))
    rh = export(
        store,
        _cfg(args.config),
        sim,
        out,
        manifest=man,
        resolved_config=Path(args.resolved_config) if args.resolved_config else None,
        populations=[Path(p) for p in pops],
        expect=expect,
        problems=json.loads(args.problems),
        schema_dir=Path(args.schema_dir) if args.schema_dir else out.resolve().parents[2] / "schema",
    )
    print(f"exported {sim} to {out} ({rh['events']} events, degraded={rh['degraded']})")
    return 0


def main_import(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m observer import",
        description="Rebuild an observer store from an exported dataset and compare the metrics.",
    )
    ap.add_argument("dataset")
    ap.add_argument("--config")
    ap.add_argument("--db", required=True, help="a new (empty) observer store")
    args = ap.parse_args(argv)
    dataset = Path(args.dataset)
    store = ObserverStore(args.db)
    sim = reimport(dataset, store, _cfg(args.config))
    got = metric_rows(store, sim)
    want = pq.read_table(dataset / "metrics.parquet").to_pylist()
    same = len(got) == len(want) and all(
        all(g.get(k) == w.get(k) for k in g if k in w) for g, w in zip(got, want, strict=True)
    )
    print(f"{sim}: {len(got)} metric rows recomputed; identical to the dataset: {same}")
    return 0 if same else 1
