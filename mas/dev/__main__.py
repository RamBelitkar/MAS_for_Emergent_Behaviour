"""``python -m mas.dev up`` — several towns on one machine (README_DISTRIBUTED_ARCHITECTURE §4).

python -m mas.dev up --towns 3                       # town-a, town-b, town-c with their local APIs
python -m mas.dev up --towns 3 --max-ticks 300 --tick-ms 100 --faults
python -m mas.dev up --towns 3 --fresh              # delete data/dev/ first

Each town runs as its own process (``python -m mas.town --network --serve --autostart``) with a
shared run id, its database in ``data/dev/`` and its log in ``logs/dev/``. Missing identity keys
are created in ``keys/``. Ctrl-C stops every town (each writes a final checkpoint).
"""

from __future__ import annotations

import argparse
import os
import secrets
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from mas.net.signing import Signer

TOWNS = ["town-a", "town-b", "town-c"]
FAULTS = (
    "network.fault_injection="
    '{"enabled": true, "drop": 0.2, "duplicate": 0.1, "reorder": 0.1, "delay_ms": [0, 300]}'
)


def ensure_keys(towns: list[str], key_dir: Path) -> None:
    for t in towns:
        path = key_dir / f"{t}.ed25519"
        if not path.exists():
            Signer.generate().save(path)
            print(f"created {path}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m mas.dev", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    up = sub.add_parser("up", help="start several towns on this machine")
    up.add_argument("--towns", type=int, default=3, choices=[1, 2, 3])
    up.add_argument("--root", default="configs")
    up.add_argument("--run-id", default="society-run-001-dev")
    up.add_argument("--max-ticks", type=int)
    up.add_argument("--tick-ms", type=int)
    up.add_argument("--faults", action="store_true", help="20%% drop, 10%% duplicates, delays, reordering")
    up.add_argument("--fresh", action="store_true", help="delete data/dev/ before starting")
    up.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="override for every town")
    args = ap.parse_args(argv)

    towns = TOWNS[: args.towns]
    data, logs = Path("data/dev"), Path("logs/dev")
    if args.fresh and data.exists():
        shutil.rmtree(data)
    data.mkdir(parents=True, exist_ok=True)
    logs.mkdir(parents=True, exist_ok=True)
    ensure_keys(TOWNS, Path("keys"))

    procs: dict[str, subprocess.Popen[bytes]] = {}
    tokens: dict[str, str] = {}
    for t in towns:
        db = data / f"{t}.sqlite"
        cmd = [
            sys.executable, "-m", "mas.town", "--config", f"{args.root}/towns/{t}.yaml", "--root", args.root,
            "--db", str(db), "--network", "--serve", "--autostart",
        ]  # fmt: skip
        cmd += ["--resume"] if db.exists() else ["--run-id", args.run_id]
        if args.max_ticks is not None:
            cmd += ["--max-ticks", str(args.max_ticks)]
        if args.tick_ms is not None:
            cmd += ["--tick-ms", str(args.tick_ms)]
        sets = list(args.set)
        if args.towns < 3:
            sets.append("network.topology=" + ('[["town-a", "town-b"]]' if args.towns == 2 else "none"))
        if args.faults:
            sets.append(FAULTS)
        for s in sets:
            cmd += ["--set", s]
        tokens[t] = secrets.token_urlsafe(24)
        log = (logs / f"{t}.log").open("ab")
        procs[t] = subprocess.Popen(
            cmd, stdout=log, stderr=subprocess.STDOUT, env={**os.environ, "MAS_LOCAL_TOKEN": tokens[t]}
        )
        print(f"{t}: pid {procs[t].pid}, log {logs / f'{t}.log'}")
    token_file = data / "tokens.txt"
    fd = os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        for t, tok in tokens.items():
            fh.write(f"{t} {tok}\n")
    print(f"local API tokens in {token_file} (mode 600). Ctrl-C stops all towns.")

    def stop_all(*_: object) -> None:
        for p in procs.values():
            if p.poll() is None:
                p.send_signal(signal.SIGTERM)

    signal.signal(signal.SIGINT, stop_all)
    signal.signal(signal.SIGTERM, stop_all)
    try:
        while any(p.poll() is None for p in procs.values()):
            time.sleep(0.5)
    finally:
        stop_all()
        for p in procs.values():
            p.wait(timeout=60)
    codes = {t: p.returncode for t, p in procs.items()}
    print("exit codes:", codes)
    return 0 if all(c == 0 for c in codes.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
