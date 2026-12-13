"""Run manifests (README_REPRODUCIBILITY §3).

A manifest pins everything needed to re-run a run: code commit, resolved config hashes, seeds,
prompt versions, model profiles, Python and package versions, hardware, and the run's place in
its experiment. ``runs/<simulation_id>/manifest.json`` is written before the towns start.
"""

from __future__ import annotations

import hashlib
import json
import platform
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any

from mas import __version__
from mas.config.loader import ResolvedTown, canonical_json

REPO = Path(__file__).resolve().parents[2]
MANIFEST_VERSION = 1


class ManifestError(Exception):
    pass


def sha256_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def _git(*args: str) -> str | None:
    try:
        out = subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip()


def code_info() -> dict[str, Any]:
    commit = _git("rev-parse", "HEAD") or "unknown"
    # untracked files outside runs/data/datasets do not change the code that runs, but edits do
    status = _git("status", "--porcelain", "--untracked-files=no")
    return {
        "commit": commit,
        "dirty": bool(status) if status is not None else True,
        "package_version": __version__,
    }


def packages_hash() -> str:
    """Hash of the installed distributions and versions (stands in for a lock file)."""
    pkgs = sorted(f"{d.metadata['Name']}=={d.version}".lower() for d in metadata.distributions())
    return sha256_bytes("\n".join(pkgs).encode())


def hardware() -> dict[str, Any]:
    info: dict[str, Any] = {"host": platform.node(), "machine": platform.machine(), "os": platform.platform()}
    if shutil.which("nvidia-smi"):
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
                capture_output=True,
                text=True,
                timeout=10,
                check=True,
            ).stdout.strip()
            info["gpu"] = out.splitlines()[0] if out else None
        except (OSError, subprocess.SubprocessError):
            info["gpu"] = None
    return info


def prompt_versions() -> dict[str, str]:
    from mas.agents.personality import PERSONALITY_VERSION
    from mas.agents.prompts import DECIDE_VERSION, REFLECT_VERSION, SUBAGENTS_VERSION

    return {
        "decision": DECIDE_VERSION,
        "reflection": REFLECT_VERSION,
        "subagents": SUBAGENTS_VERSION,
        "personality": PERSONALITY_VERSION,
    }


def models(towns: dict[str, ResolvedTown]) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for r in towns.values():
        for p in r.config.model_profiles.values():
            seen.setdefault(
                p.id,
                {
                    "profile": p.id,
                    "provider": p.provider,
                    "model": p.model,
                    "digest": p.digest,
                    "thinking": p.thinking,
                    "temperature": p.temperature,
                    "top_p": p.top_p,
                },
            )
    return [seen[k] for k in sorted(seen)]


def build(
    *,
    simulation_id: str,
    experiment_file: Path,
    experiment: dict[str, Any],
    towns: dict[str, ResolvedTown],
    seed: int,
    max_ticks: int | None,
    flags: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The manifest of one run. ``experiment`` is ``{id, condition, repeat, order}``."""
    first = next(iter(towns.values())).config
    files = {"experiment": sha256_file(experiment_file)}
    for tid, r in sorted(towns.items()):
        for src in r.sources:
            p = Path(src)
            q = p if p.is_absolute() else REPO / p
            if q.is_file():
                files[str(q.relative_to(REPO)) if q.is_relative_to(REPO) else str(q)] = sha256_file(q)
        files[f"resolved/{tid}"] = r.hash
    resolved_hash = sha256_bytes(canonical_json({t: r.hash for t, r in sorted(towns.items())}).encode())
    return {
        "manifest_version": MANIFEST_VERSION,
        "simulation_id": simulation_id,
        "experiment": experiment,
        "created_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "code": code_info(),
        "config": {
            "resolved_hash": resolved_hash,
            "town_hashes": {t: r.hash for t, r in sorted(towns.items())},
            "files": files,
        },
        "population": {
            t: sha256_bytes(canonical_json(r.config.population.model_dump(mode="json")).encode())
            for t, r in sorted(towns.items())
        },
        "seeds": {"run": seed, "derived": "hash(run, town, agent, purpose[, tick]) - mas/rng.py"},
        "max_ticks": max_ticks,
        "prompts": prompt_versions(),
        "models": models(towns),
        "hardware": {"runner": hardware()},
        "python": platform.python_version(),
        "python_executable": sys.executable,
        "packages_lock_hash": packages_hash(),
        "distributed": {
            "time_mode": first.distributed.time_mode,
            "clock_mode": first.clock.mode,
            "topology": first.network.topology if first.network else None,
            "towns": sorted(towns),
        },
        "flags": {
            "tainted": False,
            "debug": first.events.store_prompts,
            "resumed_from_crash": False,
            "degraded": False,
            **(flags or {}),
        },
    }


REQUIRED = (
    "simulation_id",
    "experiment",
    "created_at",
    "code",
    "config",
    "population",
    "seeds",
    "prompts",
    "models",
    "hardware",
    "python",
    "packages_lock_hash",
    "distributed",
    "flags",
)


def validate(man: dict[str, Any], *, registered: bool = False) -> list[str]:
    """Problems with a manifest; a registered experiment must not run on uncommitted code."""
    problems = [f"missing field {k!r}" for k in REQUIRED if k not in man]
    if problems:
        return problems
    if registered and man["code"].get("dirty"):
        problems.append("code has uncommitted changes (dirty) - refused for a registered experiment")
    if registered and man["code"].get("commit") in (None, "unknown"):
        problems.append("code commit unknown - refused for a registered experiment")
    for m in man["models"]:
        if m["provider"] != "mock" and not m.get("digest") and registered:
            problems.append(f"model profile {m['profile']} has no pinned digest")
    return problems


def write(man: dict[str, Any], run_dir: Path) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / "manifest.json"
    path.write_text(json.dumps(man, indent=2, sort_keys=True) + "\n")
    return path


def load(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text())
    return data
