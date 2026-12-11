"""``python -m mas.town`` — run one town headless (README_TOWN_RUNTIME §2).

python -m mas.town --config configs/towns/town-a.yaml                 # new run
python -m mas.town --config configs/towns/town-a.yaml --resume        # continue after a stop or crash
python -m mas.town --config configs/towns/town-a.yaml --verify        # replay check of a stored run
python -m mas.town --config configs/towns/town-a.yaml --report        # decisions, model telemetry, memory
"""

from __future__ import annotations

import argparse
import asyncio
import signal
import sys
from pathlib import Path

from mas.config.loader import ConfigError, load_town, parse_set
from mas.storage.store import StoreError, TownStore
from mas.town.replay import verify
from mas.town.report import format_report, summarize
from mas.town.runtime import TownRuntime
from mas.world.setup import SetupError


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m mas.town", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--config", required=True, help="town config file")
    ap.add_argument("--root", default="configs", help="configs directory")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="development override")
    ap.add_argument("--db", help="SQLite file (default: town.storage.path)")
    ap.add_argument("--run-id", help="simulation id for a new run (default: derived from the seed)")
    ap.add_argument("--resume", action="store_true", help="continue the run stored in --db")
    ap.add_argument("--max-ticks", type=int, help="stop at this tick (default: simulation.max_ticks)")
    ap.add_argument("--tick-ms", type=int, help="minimum wall-clock ms per tick (default: clock.tick_ms)")
    ap.add_argument("--verify", action="store_true", help="replay the stored run and compare (no simulation)")
    ap.add_argument("--report", action="store_true", help="summarise the stored run (no simulation)")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    try:
        resolved = load_town(Path(args.config), root=Path(args.root), sets=parse_set(args.set))
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    db = Path(args.db or resolved.config.town.storage.path)

    if args.report:
        store = TownStore(db, readonly=True)
        print(format_report(summarize(store)))
        store.close()
        return 0

    if args.verify:
        store = TownStore(db, readonly=True)
        report = verify(store, resolved)
        store.close()
        print(
            f"replayed ticks {report.from_tick}..{report.to_tick}: {report.events_compared} events, "
            f"{report.states_compared} states compared"
        )
        for m in report.mismatches:
            print("MISMATCH", m)
        return 0 if report.ok else 1

    try:
        rt = (
            TownRuntime.open(resolved, db)
            if args.resume
            else TownRuntime.create(resolved, db, simulation_id=args.run_id)
        )
    except (StoreError, SetupError) as exc:
        print(exc, file=sys.stderr)
        return 2

    async def _run() -> int:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, rt.request_stop)
        return await rt.run(max_ticks=args.max_ticks, tick_ms=args.tick_ms)

    try:
        last = asyncio.run(_run())
    finally:
        rt.close()
    if not args.quiet:
        print(f"{resolved.config.town.town_id}: stopped at tick {last} ({db})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
