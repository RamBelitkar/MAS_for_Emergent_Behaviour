# Deployment

**Status:** In progress (M5/M6: keys, local development society, desktop app; lab setup `python -m mas.lab` (§3) implemented and tested on one PC; the run on three LAN PCs, the node agent and `experiments preflight` are not done yet)

## 1. Purpose and scope

How to install and run the system on the lab PCs: town PCs with GPUs, the observer PC, and a single development machine. Hardware and software versions are in [README_SYSTEM_REQUIREMENTS](../01-project/README_SYSTEM_REQUIREMENTS.md).

## 2. Machine roles

| Role | Count | Runs |
|---|---|---|
| Town PC | one per town (3 planned) | model server (Ollama or vLLM), node agent, town service, Electron (town mode) |
| Observer PC | 1 | observer service, run controller / experiment runner, Electron (observer mode); optionally an extra town for tests |
| Dev machine | any | everything on localhost with mock agents (`mas dev up`) |

## 3. Install (every PC)

**Lab PCs: use the installer.** [README_INSTALLATION](README_INSTALLATION.md) is the step-by-step guide: one installer for every PC (no Python or Node.js needed), one setup file per PC, set up from the app's screen. The steps below are for development machines and for running from source.

```bash
git clone <repo> mas && cd mas
# Python
uv venv --python 3.11 && uv sync            # or: python -m venv .venv && pip install -r requirements.lock
# Desktop
cd apps/desktop && npm ci && npm run build && cd ../..
```

### 3.1 Lab setup: type the addresses once (as built)

Give each PC a fixed LAN address (DHCP reservation in the router is enough). Then, on **one** PC (usually the observer PC):
```bash
python -m mas.lab init --town town-a=192.168.1.11 --town town-b=192.168.1.12 --town town-c=192.168.1.13 \
    --observer 192.168.1.10            # optional: --run-id society-run-100-lab  --template town-a=configs/towns/x.yaml
```
This creates the missing identity keys, `configs/lab/lab.yaml` (addresses, ports, public keys, run id, code commit), one config per town in `configs/lab/` (listen on the LAN, peers and observer with inline public keys, start gate 10 min, database `data/lab/<town>.sqlite`), `prototype/configs/lab-observer.yaml`, and one **bundle** per PC in `keys/lab-bundles/<id>/` holding that PC's private key and the configs. Carry each bundle to its PC on a USB stick (or scp), never by e-mail or chat. The configs contain public keys only and may be committed instead.

On **each** PC, in the project folder:
```bash
python -m mas.lab install /media/usb/town-b   # key into keys/ (mode 600), configs into place
python -m mas.lab doctor                      # one line per check, with the fix: key matches, address
                                              # is this PC, port free, firewall command, config resolves,
                                              # model server answers, peers/observer reachable, commit, disk
python -m mas.lab start                       # town PC: town screen (display mode) + town service
python -m mas.lab start --headless            # town PC without a screen (restarts the town if it crashes)
python -m mas.lab start                       # observer PC: observer service; --ui opens its dashboard
```
The PC's role is found from the private key it holds (`--as ID` if it holds several). Unreachable peers are only warnings: the other PC may not be started yet.

**Order and outages do not matter.** A new run waits at tick 0 until all towns are connected (at most `start_gate_s`). If a PC loses the network, its town keeps running and queues what it has to send; if a PC crashes or reboots, `mas.lab start` again (or the desktop app's automatic restart) resumes the same run from the last checkpoint, and the town catches up. See [README_DISTRIBUTED_ARCHITECTURE](../04-network/README_DISTRIBUTED_ARCHITECTURE.md) §3 and [README_FAULT_TOLERANCE](../04-network/README_FAULT_TOLERANCE.md) §8. To change addresses, re-run `init` and install the new bundles.

Manual alternative: `python -m mas.keys new --id town-a` on each PC and copy the public keys into the town configs by hand.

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
python -m mas.lab start                                        # as built: lab run (§3.1)
# Manual town start (development / single-town runs):
python -m mas.town --config configs/towns/town-a.yaml
# Desktop:
cd apps/desktop && npm start -- --config configs/towns/town-a.yaml
```
Start at login (optional): Windows Task Scheduler "At log on" running `python -m mas.lab start` in the project folder; Linux a desktop autostart entry or a systemd user unit with the same command. Planned, not built: a node agent (`python -m mas.node`) that lets the observer PC start and stop towns remotely.

## 6. Observer PC

```bash
python -m mas.lab start           # observer service from prototype/configs/lab-observer.yaml (as built)
python -m mas.lab start --ui      # the same with the observer dashboard window
```
The experiment runner (`python -m mas.experiments run`) starts towns on its own machine only; experiments across the lab PCs need the node agent.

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

As built: `python -m mas.lab doctor` on each PC (§3.1). Planned: `python -m mas.experiments preflight configs/experiments/<id>.yaml` checks: all PCs reachable, node agents authenticated, model digests match, GPU free memory, disk space, clocks roughly in sync (for logs only), code commit identical on all PCs.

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
