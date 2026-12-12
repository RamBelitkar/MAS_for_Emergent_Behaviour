"""``mas.lab doctor``: is this PC ready for the lab run? Prints one line per check with a fix.

Results are OK, WARN (works, but look at it) or FAIL (the town or observer will not start).
Unreachable peers are WARN: the other PC may simply not be started yet; the town runs on its
own and connects when the peer appears.
"""

from __future__ import annotations

import shutil
import socket
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from mas.contracts.config.lab import LabConfig
from mas.lab.setup import LAB_DIR, OBSERVER_LAB, LabError, local_addresses
from mas.net.signing import KeyFileError, Signer

Level = Literal["OK", "WARN", "FAIL", "INFO"]


@dataclass
class Check:
    level: Level
    name: str
    detail: str


def reachable(host: str, port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def bindable(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


def git_commit(repo: Path) -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, timeout=10, check=True
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip()


def firewall_hint(port: int) -> str:
    if sys.platform.startswith("win"):
        return (
            f'New-NetFirewallRule -DisplayName "MAS {port}" -Direction Inbound -Protocol TCP '
            f"-LocalPort {port} -Action Allow   (PowerShell as administrator)"
        )
    if shutil.which("firewall-cmd"):
        return f"sudo firewall-cmd --add-port={port}/tcp --permanent && sudo firewall-cmd --reload"
    if shutil.which("ufw"):
        return f"sudo ufw allow {port}/tcp"
    return f"allow inbound TCP {port} from the other lab PCs"


def run(repo: Path, lab: LabConfig, me: str) -> list[Check]:
    out: list[Check] = []
    add = out.append
    is_observer = me == "observer"
    if is_observer:
        assert lab.observer is not None
        host, port, pub = lab.observer.host, lab.observer.port, lab.observer.public_key
    else:
        t = lab.town(me)
        host, port, pub = t.host, t.port, t.public_key
    add(Check("INFO", "role", f"this PC is {me} ({host}:{port}), run {lab.run_id}"))

    key = repo / "keys" / f"{me}.ed25519"
    try:
        ok = Signer.from_file(key).public == pub
        add(
            Check("OK", "identity key", f"{key.relative_to(repo)} matches the lab file")
            if ok
            else Check(
                "FAIL", "identity key", f"{key.relative_to(repo)} does not match: install this PC's bundle"
            )
        )
    except KeyFileError as exc:
        add(Check("FAIL", "identity key", f"{exc}: install this PC's bundle (python -m mas.lab install DIR)"))

    if host not in local_addresses():
        add(
            Check(
                "WARN", "address", f"{host} is not an address of this PC: check the lab file or the PC's IP"
            )
        )
    else:
        add(Check("OK", "address", f"{host} belongs to this PC"))

    if bindable(port):
        add(Check("OK", "listen port", f"{port} is free"))
    else:
        add(Check("WARN", "listen port", f"{port} is in use: is the {me} service already running?"))
    add(Check("INFO", "firewall", f"other PCs must reach TCP {port}: {firewall_hint(port)}"))

    if is_observer:
        cfg = repo / OBSERVER_LAB
        add(
            Check("OK", "config", f"{OBSERVER_LAB} present")
            if cfg.exists()
            else Check("FAIL", "config", f"{OBSERVER_LAB} missing: run init or install the bundle")
        )
        for t in lab.towns:
            add(Check("INFO", f"town {t.town_id}", f"towns dial in to this PC from {t.host}"))
    else:
        cfg_path = repo / LAB_DIR / f"{me}.yaml"
        try:
            from mas.config.loader import ConfigError, load_town

            resolved = load_town(cfg_path, root=repo / "configs")
            add(
                Check("OK", "config", f"{cfg_path.relative_to(repo)} resolves (hash {resolved.hash[:19]}...)")
            )
            add_models(out, resolved.config)
        except (ConfigError, OSError) as exc:
            add(Check("FAIL", "config", f"{cfg_path.relative_to(repo)}: {exc}"))
        for p in lab.towns:
            if p.town_id == me:
                continue
            add(
                Check("OK", f"peer {p.town_id}", f"{p.host}:{p.port} answers")
                if reachable(p.host, p.port)
                else Check(
                    "WARN",
                    f"peer {p.town_id}",
                    f"{p.host}:{p.port} not reachable yet (not started, or blocked by its firewall); "
                    "this town runs on its own and connects when it appears",
                )
            )
        if lab.observer is not None:
            o = lab.observer
            add(
                Check("OK", "observer", f"{o.host}:{o.port} answers")
                if reachable(o.host, o.port)
                else Check(
                    "WARN", "observer", f"{o.host}:{o.port} not reachable yet; events are kept and sent later"
                )
            )

    commit = git_commit(repo)
    if lab.code_commit and commit and commit != lab.code_commit:
        add(
            Check(
                "WARN",
                "code",
                f"commit {commit[:10]} differs from the lab's {lab.code_commit[:10]}: git pull",
            )
        )
    else:
        add(Check("OK" if commit else "INFO", "code", f"commit {commit[:10] if commit else 'unknown'}"))

    data = repo / "data"
    data.mkdir(exist_ok=True)
    free_gb = shutil.disk_usage(data).free / 1e9
    add(Check("OK" if free_gb > 5 else "WARN", "disk", f"{free_gb:.0f} GB free in data/"))
    return out


def add_models(out: list[Check], cfg: object) -> None:
    from mas.contracts.config import TownConfig

    assert isinstance(cfg, TownConfig)
    if cfg.population.agent_kind != "llm":
        out.append(Check("OK", "models", f"{cfg.population.agent_kind} agents: no model server needed"))
        return
    for name, prof in sorted(cfg.model_profiles.items()):
        if prof.provider == "mock":
            continue
        base = (prof.endpoint or "http://127.0.0.1:11434").rstrip("/")
        url = base + ("/api/tags" if prof.provider == "ollama" else "/models")
        try:
            with urllib.request.urlopen(url, timeout=3) as resp:
                ok = resp.status == 200
        except OSError:
            ok = False
        out.append(
            Check("OK", f"model {name}", f"{prof.provider} answers at {base}")
            if ok
            else Check(
                "FAIL",
                f"model {name}",
                f"no {prof.provider} server at {base}: start it (README_DEPLOYMENT §4)",
            )
        )


def render(checks: list[Check]) -> str:
    width = max(len(c.name) for c in checks)
    return "\n".join(f"{c.level:<5} {c.name:<{width}}  {c.detail}" for c in checks)


def failed(checks: list[Check]) -> bool:
    return any(c.level == "FAIL" for c in checks)


__all__ = ["Check", "LabError", "failed", "render", "run"]
