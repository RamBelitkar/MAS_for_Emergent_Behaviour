# Observer station (M7, M8)

The monitoring phase of MAS for Emergent Behaviour. Towns push copies of their events to this observer; it rebuilds the society, computes emergence metrics, flags pattern candidates, warns about agents at risk and explains why agents went down. It is **passive**: it sends nothing to towns except handshake replies, acks and resend requests, and its recommendations are recorded, never applied.

Design: [README_OBSERVER_SYSTEM](../docs/05-research/README_OBSERVER_SYSTEM.md), [README_EMERGENCE_ENGINE](../docs/05-research/README_EMERGENCE_ENGINE.md), [README_EMERGENCE_METRICS](../docs/05-research/README_EMERGENCE_METRICS.md), [README_PREDICTION_ENGINE](../docs/05-research/README_PREDICTION_ENGINE.md), [README_GLOBAL_DASHBOARD](../docs/06-desktop/README_GLOBAL_DASHBOARD.md).

```text
 town-a ─┐  signed batches (WS, town dials out)            ┌─ Society · Patterns · Predictions
 town-b ─┼─► observer/ingest ─► store ─► monitor ─► api ───┤   Towns (pixel) · System
 town-c ─┘    acks/resend only      society → metrics       └─ frontend/ (served at :8302), electron/ shell
                                    → detectors → predictor → recommendations (recorded only)
```

| Folder | What |
|---|---|
| `observer/` | Python package: `ingest` (link + validation), `store` (SQLite), `society` (derived state), `metrics`, `detectors`, `predictor`, `monitor`, `api`, `__main__` |
| `frontend/` | React dashboard (pixel HUD theme); reuses the town app's pixel renderer from `apps/desktop/renderer/src/pixel` |
| `electron/` | window that starts the observer if needed and shows the dashboard |
| `configs/observer.yaml` | ports, storage, keys, allowed towns, windows, detector thresholds (`thresholds:`) |
| `tests/` | crypto copy, link end to end (restart, keys, passivity), planted-pattern calibration, live predictor check |
| `legacy/` | the first single-world prototype, unchanged |

## Run

From the repo root, with the project's virtual environment (`pip install -e '.[dev]'`):

```bash
# once: keys (git-ignored) for the observer and each town
.venv/bin/python -m mas.keys new --id observer
.venv/bin/python -m mas.keys new --id town-a        # town-b, town-c …
(cd prototype/frontend && npm install && npm run build)

# the observer: towns connect to :8301, dashboard on http://127.0.0.1:8302
(cd prototype && ../.venv/bin/python -m observer)
#   or in a window:  apps/desktop/node_modules/.bin/electron prototype/electron

# towns push to it (one run id for the whole society)
.venv/bin/python -m mas.town --config configs/towns/town-a.yaml --network --run-id society-run-001-dev \
    --observer ws://127.0.0.1:8301 --observer-key ed25519:file:keys/observer.pub
```

For the lab PCs, `python -m mas.lab init` writes `configs/lab-observer.yaml` (LAN listen address, the towns' public keys) and `python -m mas.lab start` runs the observer from it (docs/07-operations/README_DEPLOYMENT.md §3.1). By hand: on a LAN, set `listen.host` in `configs/observer.yaml` and give each town `network.observer: {url, public_key}`. The observer only accepts towns listed under `towns:` with their public keys. Options: `python -m observer --db PATH --listen-port N --api-port N --rebuild --quiet`. On start, every output is recomputed from the stored events with the current detector version.

## Export, training and mitigation (M8)

```bash
# dataset from a stored run: Parquet + CSV tables, manifest, dataset card, health report
(cd prototype && ../.venv/bin/python -m observer export --db PATH --out DIR)
(cd prototype && ../.venv/bin/python -m observer import DIR --db NEW.sqlite)   # rebuild from a dataset
.venv/bin/python -m mas.datasets verify DIR                                     # checksums + event checks
# train a prediction model from exported runs (leave-one-run-out evaluation)
(cd prototype && ../.venv/bin/python -m observer train DIR1 DIR2 ... --out ../models/prediction/NAME.json)
```
Set `prediction_model:` in the observer config to use a trained model. Mitigation is **off** by default: it needs `mitigation.enabled: true` in the observer config *and* allowed intervention types in the town's experiment condition (double opt-in). Interventions are signed, checked by the town and applied only through `mas/world/mitigation.py`; see [README_MITIGATION_ENGINE](../docs/05-research/README_MITIGATION_ENGINE.md). Experiments are normally driven by `python -m mas.experiments run`, which starts this observer itself.

## Check

```bash
.venv/bin/python -m pytest prototype/tests            # also part of scripts/check.sh
(cd prototype/frontend && npm run check)              # typecheck, token rule, build
```
