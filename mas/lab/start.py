"""``mas.lab start``: run this PC's part of the lab, and restart it if it crashes.

Town PC, with the screen (default): opens the desktop app in display mode; the app starts the
town service and restarts it with ``--resume`` if it dies. Town PC, ``--headless``: this process
supervises ``python -m mas.town`` itself. Observer PC: supervises the observer service; ``--ui``
also opens the observer dashboard window.

A town whose database exists always resumes, so starting again after a crash, a reboot or a
power cut continues the same run from its last checkpoint. Peers and the observer catch up on
their own (durable outbox, resend from the observer's last acknowledged sequence).
"""

from __future__ import annotations

import shutil
import signal
import subprocess
import sys
import time
from collections import deque
from pathlib import Path
from types import FrameType

from mas.contracts.config.lab import LabConfig
from mas.lab.setup import LAB_DIR, OBSERVER_LAB

MAX_RESTARTS_PER_HOUR = 10


def town_db(town_id: str) -> str:
    return f"data/lab/{town_id}.sqlite"


def town_command(repo: Path, lab: LabConfig, town_id: str, python: str) -> list[str]:
    db = town_db(town_id)
    cmd = [python, "-m", "mas.town", "--config", str(LAB_DIR / f"{town_id}.yaml"), "--network", "--db", db]
    cmd += ["--resume"] if (repo / db).exists() else ["--run-id", lab.run_id]
    return cmd


def observer_command(python: str) -> list[str]:
    return [python, "-m", "observer", "--config", str(OBSERVER_LAB.relative_to("prototype"))]


def desktop_command(repo: Path, lab: LabConfig, town_id: str, python: str) -> list[str]:
    npm = shutil.which("npm") or "npm"
    args = ["--config", str(LAB_DIR / f"{town_id}.yaml"), "--db", town_db(town_id)]
    args += ["--network", "--run-id", lab.run_id, "--autostart", "--display", "--python", python]
    args += ["--repo", str(repo)]
    return [npm, "--prefix", str(repo / "apps" / "desktop"), "start", "--", *args]


def supervise(cmd_for: object, cwd: Path, *, name: str, done_codes: tuple[int, ...] = (0,)) -> int:
    """Run the command; restart it with backoff when it fails. Ctrl-C stops it cleanly.

    ``cmd_for`` is a callable returning the command to run now (a town switches to ``--resume``
    once its database exists).
    """
    assert callable(cmd_for)
    restarts: deque[float] = deque()
    delay = 2.0
    stopping = False
    child: subprocess.Popen[bytes] | None = None

    def _stop(_sig: int, _frame: FrameType | None) -> None:
        nonlocal stopping
        stopping = True
        if child is not None and child.poll() is None:
            child.terminate()  # SIGTERM; the town writes a final checkpoint

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    while True:
        cmd = cmd_for()
        print(f"[lab] starting {name}: {' '.join(cmd)}", flush=True)
        started = time.monotonic()
        child = subprocess.Popen(cmd, cwd=cwd)
        code = child.wait()
        if stopping:
            print(f"[lab] {name} stopped", flush=True)
            return 0
        if code in done_codes:
            print(f"[lab] {name} finished (exit {code})", flush=True)
            return 0
        now = time.monotonic()
        restarts.append(now)
        while restarts and now - restarts[0] > 3600:
            restarts.popleft()
        if len(restarts) > MAX_RESTARTS_PER_HOUR:
            print(
                f"[lab] {name} failed {len(restarts)} times in an hour; giving up (see its log)", flush=True
            )
            return code
        if now - started > 300:
            delay = 2.0  # it ran for a while: this is a new failure, not a crash loop
        print(f"[lab] {name} exited with {code}; restarting in {delay:.0f} s (it resumes)", flush=True)
        time.sleep(delay)
        delay = min(60.0, delay * 2)


def start(repo: Path, lab: LabConfig, me: str, *, headless: bool, ui: bool) -> int:
    python = sys.executable
    if me == "observer":
        if ui:
            npm = shutil.which("npm") or "npm"
            electron = repo / "prototype" / "electron"
            cmd = [
                npm,
                "--prefix",
                str(electron),
                "start",
                "--",
                "--config",
                str(OBSERVER_LAB.relative_to("prototype")),
            ]
            return supervise(lambda: cmd, repo, name="observer station window")
        return supervise(lambda: observer_command(python), repo / "prototype", name="observer")
    if headless:
        return supervise(lambda: town_command(repo, lab, me, python), repo, name=me)
    cmd = desktop_command(repo, lab, me, python)
    print(f"[lab] opening the {me} screen: {' '.join(cmd)}", flush=True)
    return subprocess.call(cmd, cwd=repo)
