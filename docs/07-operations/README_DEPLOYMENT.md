# Deployment

**Status:** In progress (M5/M6: keys, local development society, desktop app; LAN install guide still design)

## 1. Purpose and scope

How to install and run the system on the lab PCs: town PCs with GPUs, the observer PC, and a single development machine. Hardware and software versions are in [README_SYSTEM_REQUIREMENTS](../01-project/README_SYSTEM_REQUIREMENTS.md).

## 2. Machine roles

| Role | Count | Runs |
|---|---|---|
| Town PC | one per town (3 planned) | model server (Ollama or vLLM), node agent, town service, Electron (town mode) |
| Observer PC | 1 | observer service, run controller / experiment runner, Electron (observer mode); optionally an extra town for tests |
| Dev machine | any | everything on localhost with mock agents (`mas dev up`) |

## 3. Install (every PC)

```bash
git clone <repo> mas && cd mas
# Python
uv venv --python 3.11 && uv sync            # or: python -m venv .venv && pip install -r requirements.lock
# Desktop
cd apps/desktop && npm ci && npm run build && cd ../..
# Keys (once per machine)
python -m mas.keys new --id town-a          # town PCs: town-a, town-b, town-c; observer: observer, controller
```
Copy public keys to the observer PC; it builds the shared `configs/network/lab.yaml` with all public keys and addresses, then distributes it (git commit or copy).

## 4. Town PC: model server

**Ollama (default)**
```bash
# install Ollama; then download through the project script (README_OPEN_MODELS)
python -m mas.models list                       # what fits this GPU
python -m mas.models pull --recommended         # or: pull qwen3-8b mistral-7b embed-nomic
# environment (service settings):
OLLAMA_HOST=127.0.0.1:11434        # localhost only: the town service runs on the same PC
OLLAMA_NUM_PARALLEL=4
OLLAMA_MAX_LOADED_MODELS=2
OLLAMA_KEEP_ALIVE=24h
```
Smaller GPUs (6 GB, e.g. a laptop RTX 3050): use the `qwen3-4b` or `gemma3-4b` profile (`max_concurrency: 2`); `configs/towns/town-a-llm.yaml` runs ten agents on `qwen3-4b` with the lockstep clock. A 7B Q4 model fits in 6 GB only with a reduced `context_window`.
If a migrated agent needs a model served by another PC, bind to the LAN IP and allow only the other town PCs in the firewall.

**vLLM (optional, higher throughput, Linux)**
```bash
vllm serve Qwen/Qwen3-8B --port 8000 --max-model-len 8192 --gpu-memory-utilization 0.85
```
Profile: `provider: openai_compat`, `endpoint: http://127.0.0.1:8000/v1`.

Check: `python -m mas.models check qwen3-8b embed-nomic` (latency, structured output, digest).

## 5. Town PC: services

```bash
python -m mas.node --config configs/node/lab-pc-1.yaml         # node agent; install as a service
# Manual town start (development / single-town runs):
python -m mas.town --config configs/towns/town-a.yaml
# Desktop:
cd apps/desktop && npm start -- --mode town
```
Windows: install node agent with NSSM or Task Scheduler at startup. Linux: systemd unit `mas-node.service` (template in `deploy/systemd/`).

## 6. Observer PC

```bash
python -m mas.observer --config configs/observer/lab.yaml
cd apps/desktop && npm start -- --mode observer
python -m mas.experiments run configs/experiments/exp-connectivity.yaml
```

## 7. Ports and firewall

| Port | Service | Bind | Allow from |
|---|---|---|---|
| 8001 | node agent | LAN | observer PC |
| 8101 | town local API | 127.0.0.1 | — |
| 8201 | town P2P | LAN | other town PCs |
| 8301 | observer ingestion | LAN | town PCs |
| 8302 | observer API | 127.0.0.1 | — |
| 8401 | controller | LAN | town PCs |
| 11434 / 8000 | Ollama / vLLM | 127.0.0.1 (default) | — |

Windows: `New-NetFirewallRule -DisplayName "MAS P2P" -Direction Inbound -Protocol TCP -LocalPort 8201 -RemoteAddress <town IPs> -Action Allow`.

## 8. Pre-run checklist

`python -m mas.experiments preflight configs/experiments/<id>.yaml` checks: all PCs reachable, node agents authenticated, model digests match, GPU free memory, disk space, clocks roughly in sync (for logs only), code commit identical on all PCs.

## 9. Updating

`git pull && uv sync && (cd apps/desktop && npm ci && npm run build)` on every PC; preflight verifies the same commit everywhere. Never update during an experiment.

## 10. Development setup

```bash
python -m mas.keys new --id town-a              # once per town PC (keys/ is git-ignored)
python -m mas.dev up --towns 3 --max-ticks 300  # 3 town processes on localhost, linked, autostarted
python -m mas.dev up --towns 3 --faults --fresh # with fault injection, new databases
```
`mas.dev up` creates missing keys, starts each town with `--network --serve --autostart`, keeps databases in `data/dev/` and logs in `logs/dev/`, and writes the local API tokens to `data/dev/tokens.txt` (mode 600). Ctrl-C stops all towns. The observer option arrives with M7.

Desktop app: `cd apps/desktop && npm install && npm start` (add `-- --config configs/towns/town-b.yaml` for another town). The window can be closed while the town keeps running; start the app again to re-attach.

## 11. Acceptance criteria

- Fresh PC to running town in < 30 minutes following this document.
- Preflight catches a wrong model digest and a missing peer.

## 12. Open questions

- Windows or Linux on town PCs? vLLM needs Linux (or WSL2). Ollama works on both.
