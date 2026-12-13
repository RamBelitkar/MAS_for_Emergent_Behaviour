"""``python -m mas.lab`` — set up and run the multi-PC lab with as little typing as possible.

Once, on one PC (usually the observer PC):
  python -m mas.lab init --town town-a=192.168.1.11 --town town-b=192.168.1.12 \\
      --town town-c=192.168.1.13 --observer 192.168.1.10
  -> configs/lab/ (lab.yaml + one config per town), prototype/configs/lab-observer.yaml,
     keys/lab-bundles/<id>/ (one folder per PC, with that PC's private key)

On each PC (after copying its bundle there, e.g. by USB stick):
  python -m mas.lab install /media/usb/town-a     # key into keys/, configs into place
  python -m mas.lab doctor                        # checks this PC; prints fixes
  python -m mas.lab start                         # town PC: opens the town screen and runs the town
  python -m mas.lab start --headless              # town PC without a screen
  python -m mas.lab start                         # observer PC: observer service (--ui: dashboard)

Start order does not matter: a new run waits up to ``start_gate_s`` (default 10 min) at tick 0
for the other towns, and a town that loses its links keeps running and catches up later.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from mas.lab import doctor
from mas.lab.setup import LabError, init, install, load_lab, pack, role_info, whoami
from mas.lab.start import start

REPO = Path(__file__).resolve().parents[2]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m mas.lab", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--repo", default=str(REPO), help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="write the lab file, the configs and one bundle per PC")
    p.add_argument("--town", action="append", required=True, metavar="ID=HOST[:PORT]")
    p.add_argument("--observer", metavar="HOST[:PORT]", help="observer PC (omit for towns only)")
    p.add_argument("--run-id", default="society-run-100-lab", help="simulation id shared by all towns")
    p.add_argument(
        "--template", action="append", default=[], metavar="ID=FILE", help="town config to derive from"
    )
    p.add_argument(
        "--start-gate", type=int, default=600, help="seconds a new run waits for all towns (0: none)"
    )
    p.add_argument("--pack", metavar="DIR", help="also write one setup file per PC (<id>.maslab) into DIR")

    p = sub.add_parser("install", help="install a bundle made by init on this PC")
    p.add_argument("bundle")
    p.add_argument("--force", action="store_true", help="replace a different existing key")

    p = sub.add_parser("whoami", help="print this PC's role and files (JSON; used by the desktop app)")
    p.add_argument("--as", dest="me", metavar="ID")

    for name, text in (("doctor", "check this PC"), ("start", "run this PC's town or the observer")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--as", dest="me", metavar="ID", help="role, if this PC holds several keys")
        if name == "start":
            p.add_argument("--headless", action="store_true", help="town without the desktop screen")
            p.add_argument("--ui", action="store_true", help="observer: open the dashboard window")
    args = ap.parse_args(argv)
    repo = Path(args.repo)

    try:
        if args.cmd == "init":
            towns = []
            for spec in args.town:
                town_id, sep, addr = spec.partition("=")
                if not sep:
                    raise LabError(f"--town {spec}: use ID=HOST[:PORT]")
                towns.append((town_id, addr))
            templates = dict(t.split("=", 1) for t in args.template)
            from mas.lab.doctor import git_commit

            bundles = init(
                repo,
                towns=towns,
                observer=args.observer,
                run_id=args.run_id,
                templates=templates,
                start_gate_s=args.start_gate,
                code_commit=git_commit(repo),
            )
            print("wrote configs/lab/ and the bundles:")
            for b in bundles:
                print(f"  {b.relative_to(repo)}   -> copy to the {b.name} PC (it holds a private key)")
            if args.pack:
                print("setup files for the packaged app:")
                for b in bundles:
                    print(f"  {pack(b, Path(args.pack).resolve())}")
            print("then on each PC: python -m mas.lab install <bundle> && python -m mas.lab doctor")
            return 0
        if args.cmd == "install":
            for item in install(repo, Path(args.bundle), force=args.force):
                print(f"installed {item}")
            print("next: python -m mas.lab doctor")
            return 0
        lab = load_lab(repo)
        me = whoami(repo, lab, args.me)
        if args.cmd == "whoami":
            print(json.dumps(role_info(lab, me)))
            return 0
        if args.cmd == "doctor":
            checks = doctor.run(repo, lab, me)
            print(doctor.render(checks))
            return 1 if doctor.failed(checks) else 0
        checks = doctor.run(repo, lab, me)
        if doctor.failed(checks):
            print(doctor.render([c for c in checks if c.level == "FAIL"]), file=sys.stderr)
            print("fix the FAIL lines first (python -m mas.lab doctor)", file=sys.stderr)
            return 1
        return start(repo, lab, me, headless=args.headless, ui=args.ui)
    except (LabError, ValidationError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
