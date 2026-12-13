"""``mas-node``: the one program the packaged desktop app runs (README_INSTALLATION §7).

PyInstaller freezes this file with ``mas`` and the observer (``prototype/observer``) into
``mas-node[.exe]``, so the lab PCs need no Python install. Sub-commands:

  mas-node town ...       = python -m mas.town ...
  mas-node observer ...   = python -m observer ...      (run from the data folder's prototype/)
  mas-node lab ...        = python -m mas.lab ...
  mas-node keys ...       = python -m mas.keys ...

Run from source (development): ``python packaging/mas_node.py town --config ...``.
"""

from __future__ import annotations

import multiprocessing
import sys
from pathlib import Path


def main() -> int:
    multiprocessing.freeze_support()
    if not getattr(sys, "frozen", False):  # from source: the observer lives in prototype/
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "prototype"))
    if len(sys.argv) < 2 or sys.argv[1] not in ("town", "observer", "lab", "keys", "--version"):
        print(__doc__, file=sys.stderr)
        return 2
    cmd, rest = sys.argv[1], sys.argv[2:]
    if cmd == "--version":
        from importlib.metadata import PackageNotFoundError, version

        try:
            print(version("mas"))
        except PackageNotFoundError:
            print("unknown")
        return 0
    if cmd == "town":
        from mas.town.__main__ import main as run
    elif cmd == "lab":
        from mas.lab.__main__ import main as run
    elif cmd == "keys":
        from mas.keys.__main__ import main as run  # type: ignore[no-redef]
    else:
        from observer.__main__ import main as run  # type: ignore[no-redef]
    return int(run(rest) or 0)


if __name__ == "__main__":
    sys.exit(main())
