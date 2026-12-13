"""``python -m mas.town`` — run one town headless (README_TOWN_RUNTIME §2).

python -m mas.town --config configs/towns/town-a.yaml                 # new run
python -m mas.town --config configs/towns/town-a.yaml --resume        # continue after a stop or crash
python -m mas.town --config configs/towns/town-a.yaml --verify        # replay check of a stored run
python -m mas.town --config configs/towns/town-a.yaml --report        # decisions, model telemetry, memory
python -m mas.town --config configs/towns/town-a.yaml --serve         # + local API for the desktop app
python -m mas.town --config configs/towns/town-a.yaml --network --run-id society-run-001-dev
                                                                      # + links to other towns (M6)
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import signal
import sys
from pathlib import Path
from typing import Any

from mas.config.loader import ConfigError, load_town, parse_set
from mas.net.signing import KeyFileError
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
    ap.add_argument("--serve", action="store_true", help="serve the local API on 127.0.0.1 (desktop app)")
    ap.add_argument("--api-port", type=int, help="local API port (default: town.api.port)")
    ap.add_argument("--autostart", action="store_true", help="with --serve: start the run at once")
    ap.add_argument("--exit-when-stopped", action="store_true", help="with --serve: exit when the run stops")
    ap.add_argument("--exit-with-parent", action="store_true", help="stop when the parent process exits")
    ap.add_argument("--network", action="store_true", help="connect to the peer towns in the network section")
    ap.add_argument(
        "--observer", metavar="URL", help="push events to this observer (default: network.observer)"
    )
    ap.add_argument(
        "--observer-key",
        metavar="SPEC",
        help="observer public key, e.g. ed25519:file:keys/observer.pub (default: network.observer)",
    )
    ap.add_argument("--sample-every", type=int, default=10, help="ticks between town.state_sampled events")
    ap.add_argument(
        "--experiment",
        metavar="EXP:CONDITION:REPEAT",
        help="tag every event of a new run with its experiment, condition and repeat (experiment runner)",
    )
    ap.add_argument(
        "--manifest", metavar="FILE", help="run manifest: a new run starts with a run.started event"
    )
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

    if args.network and not args.resume and not args.run_id:
        print("--network needs a --run-id shared by all towns of the run", file=sys.stderr)
        return 2
    try:
        experiment, run_started = _experiment_args(args, resolved.hash)
        rt = (
            TownRuntime.open(resolved, db)
            if args.resume
            else TownRuntime.create(
                resolved, db, simulation_id=args.run_id, experiment=experiment, run_started=run_started
            )
        )
    except (StoreError, SetupError, ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 2

    obs = resolved.config.network.observer if resolved.config.network else None
    args.observer = args.observer or (obs.url if obs else None)
    args.observer_key = args.observer_key or (obs.public_key if obs else None)
    if args.observer and not args.observer_key:
        print("--observer needs --observer-key (the observer's public key)", file=sys.stderr)
        return 2
    if args.serve or args.network or args.observer:
        try:
            code = asyncio.run(_service(rt, args))
        except (SetupError, KeyFileError, ValueError) as exc:
            print(exc, file=sys.stderr)
            code = 2
        finally:
            rt.close()
        if not args.quiet:
            print(f"{resolved.config.town.town_id}: stopped at tick {rt.tick} ({db})")
        return code

    async def _run() -> int:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            with contextlib.suppress(NotImplementedError):  # Windows: stop via the API or the console
                loop.add_signal_handler(sig, rt.request_stop)
        return await rt.run(max_ticks=args.max_ticks, tick_ms=args.tick_ms)

    try:
        last = asyncio.run(_run())
    finally:
        rt.close()
    if not args.quiet:
        print(f"{resolved.config.town.town_id}: stopped at tick {last} ({db})")
    return 0


def _experiment_args(args: argparse.Namespace, config_hash: str) -> tuple[Any, Any]:
    """``--experiment`` and ``--manifest`` (README_EXPERIMENT_PROTOCOL §8, README_REPRODUCIBILITY §3)."""
    import hashlib
    import json

    from mas.contracts.events.catalogue import RunStarted
    from mas.contracts.events.envelope import ExperimentRef

    experiment = None
    if args.experiment:
        exp, cond, rep = args.experiment.rsplit(":", 2)
        experiment = ExperimentRef(experiment_id=exp, condition_id=cond, repeat=int(rep))
    run_started = None
    if args.manifest:
        raw = Path(args.manifest).read_bytes()
        man = json.loads(raw)
        run_started = RunStarted(
            manifest_hash="sha256:" + hashlib.sha256(raw).hexdigest(),
            config_hash=config_hash,
            code_commit=str((man.get("code") or {}).get("commit", "unknown")),
            config_hashes=dict((man.get("config") or {}).get("town_hashes", {})),
        )
    return experiment, run_started


async def _service(rt: TownRuntime, args: argparse.Namespace) -> int:
    import os
    import secrets

    import uvicorn

    from mas.net.node import NetNode
    from mas.town.api import create_app
    from mas.town.service import TownService

    cfg = rt.cfg
    net = None
    if args.network:
        if cfg.network is None:
            raise ValueError("the town config has no network section")
        net = NetNode.from_config(
            cfg,
            simulation_id=rt.simulation_id,
            store=rt.store,
            seed=rt.seed,
            tick=lambda: rt.tick,
            run_state=lambda: rt.run_state,
        )
    token = os.environ.get(cfg.security.local_api_token_env)
    if args.serve and not token:
        token = secrets.token_urlsafe(32)
        print(f"{cfg.security.local_api_token_env}={token}", file=sys.stderr)
    service = TownService(
        rt,
        max_ticks=args.max_ticks,
        tick_ms=args.tick_ms,
        token=token,
        net=net,
        exit_when_stopped=args.exit_when_stopped or not args.serve,
        exit_with_parent=args.exit_with_parent,
    )
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):  # Windows: the app stops it via /control/stop
            loop.add_signal_handler(sig, service.shutdown.set)

    class _Server(uvicorn.Server):
        @contextlib.contextmanager
        def capture_signals(self):  # type: ignore[no-untyped-def]  # signals are handled above
            yield

    link = None
    async with service.running():
        if args.observer:
            from mas.town.observer_link import ObserverLink

            link = ObserverLink.from_args(
                rt, args.observer, args.observer_key, base=Path.cwd(), sample_every=args.sample_every
            )
            link.start()
            service.observer_view = link.view
            if not args.quiet:
                print(f"{cfg.town.town_id}: pushing events to the observer at {args.observer}", flush=True)
        server = None
        api_task = None
        if args.serve:
            port = args.api_port or cfg.town.api.port
            if cfg.town.api.host not in ("127.0.0.1", "localhost"):
                print(
                    f"town.api.host {cfg.town.api.host} ignored: the local API binds 127.0.0.1 only",
                    file=sys.stderr,
                )
            config = uvicorn.Config(
                create_app(service), host="127.0.0.1", port=port, log_level="warning", lifespan="off"
            )
            server = _Server(config)
            api_task = asyncio.create_task(server.serve(), name="local-api")
            if not args.quiet:
                print(f"{cfg.town.town_id}: local API on http://127.0.0.1:{port}", flush=True)
        if args.autostart or not args.serve:
            service.start("autostart")
        await service.shutdown.wait()
        if server is not None and api_task is not None:
            server.should_exit = True
            await api_task
    if link is not None:  # after the run stopped: push the final events too
        await link.stop()
    return 1 if rt.run_state == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
