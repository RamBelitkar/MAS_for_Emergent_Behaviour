"""``python -m observer --config configs/observer.yaml`` (run from prototype/).

Starts the ingestion port (towns push to it) and the read-only API + dashboard on 127.0.0.1.
``--rebuild`` recomputes all outputs from the stored events and exits (offline mode).
``python -m observer export|import|train ...``: dataset export, re-import, predictor training (M8).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import signal
import sys
from pathlib import Path

from .api import create_app
from .config import ObserverConfig
from .crypto import KeyError_, Signer, decode_public
from .ingest import Ingest
from .monitor import Monitor
from .store import ObserverStore

HERE = Path(__file__).resolve().parent.parent


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("export", "import", "train"):
        if argv[0] == "train":
            from .train import main as main_train

            return main_train(argv[1:])
        from .export import main_export, main_import

        return (main_export if argv[0] == "export" else main_import)(argv[1:])
    ap = argparse.ArgumentParser(prog="python -m observer", description=__doc__)
    ap.add_argument("--config", default=str(HERE / "configs" / "observer.yaml"))
    ap.add_argument("--db", help="observer store (default: storage in the config)")
    ap.add_argument("--listen-host", help="ingestion address (default: listen.host in the config)")
    ap.add_argument("--listen-port", type=int)
    ap.add_argument("--api-port", type=int)
    ap.add_argument("--rebuild", action="store_true", help="recompute outputs from stored events, then exit")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    cfg = ObserverConfig.load(args.config)
    store = ObserverStore(Path(args.db) if args.db else cfg.path(cfg.storage))
    monitor = Monitor(cfg, store)
    if args.rebuild:
        monitor.rebuild()
        for run in store.runs():
            print(run["simulation_id"], monitor.summary(run["simulation_id"])["prediction"])
        return 0
    try:
        signer = Signer.from_file(cfg.path(cfg.identity_key))
    except (KeyError_, OSError) as exc:
        print(exc, file=sys.stderr)
        return 2
    keys = {}
    for t in cfg.towns:
        try:
            keys[t.town_id] = decode_public(t.public_key, cfg.base)
        except (KeyError_, OSError) as exc:
            print(f"observer: {t.town_id} cannot push until its key exists ({exc})", file=sys.stderr)
    if not keys:
        print("observer: no town keys found (python -m mas.keys new --id town-a)", file=sys.stderr)
        return 2
    return asyncio.run(_serve(cfg, store, monitor, signer, keys, args))


async def _serve(cfg, store, monitor, signer, keys, args) -> int:  # type: ignore[no-untyped-def]
    import uvicorn

    monitor.rebuild()  # outputs are always derived from the stored events
    ingest = Ingest(store, keys, signer, monitor.on_events)
    if cfg.mitigation.enabled:  # M8 experimental condition; towns still apply only what they allow
        monitor.dispatch = ingest.send_intervention
        print(f"observer: MITIGATION ON ({len(cfg.mitigation.policy)} rule(s))", flush=True)
    await ingest.start(args.listen_host or cfg.listen.host, args.listen_port or cfg.listen.port)
    api_port = args.api_port or cfg.api.port
    app = create_app(monitor, HERE / "frontend" / "dist")

    class _Server(uvicorn.Server):
        @contextlib.contextmanager
        def capture_signals(self):  # type: ignore[no-untyped-def]
            yield

    server = _Server(
        uvicorn.Config(app, host="127.0.0.1", port=api_port, log_level="warning", lifespan="off")
    )
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):  # Windows: no loop signal handlers
            loop.add_signal_handler(sig, stop.set)
    task = asyncio.create_task(server.serve())
    if not args.quiet:
        print(f"observer: towns push to ws://{cfg.listen.host}:{ingest.port}", flush=True)
        print(f"observer: dashboard on http://127.0.0.1:{api_port}", flush=True)
    await stop.wait()
    server.should_exit = True
    await task
    await ingest.stop()
    store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
