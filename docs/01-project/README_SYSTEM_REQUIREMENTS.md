# System Requirements

**Status:** Design (GPU figures to be confirmed by load tests in milestone M3)

## 1. Purpose and scope

Hardware, software, network and model requirements for town PCs, the observer PC and development machines.

## 2. Hardware

### Town PC (one per town, GPU)
| Component | Minimum | Recommended | Why |
|---|---|---|---|
| GPU | NVIDIA, 12 GB VRAM | 16–24 GB VRAM | 7–8B models at Q4/Q5 need ~5–7 GB; 14B ~9–11 GB; KV cache for parallel requests needs the rest |
| CPU | 6 cores | 8+ cores | town service, embeddings fallback |
| RAM | 16 GB | 32 GB | model loading, SQLite cache |
| Disk | 50 GB free SSD | 200 GB SSD | models (5–10 GB each), snapshots, logs |
| Network | 1 Gbit Ethernet | same | wired LAN preferred over Wi-Fi |

### Observer PC
| Component | Minimum | Recommended |
|---|---|---|
| GPU | not required | optional (embeddings for topic clustering faster) |
| CPU | 8 cores | 12+ |
| RAM | 16 GB | 32 GB |
| Disk | 200 GB SSD | 1 TB SSD (datasets of all experiments + backups) |

### Development machine
Any modern laptop; mock agents need no GPU. A small model (e.g. 3B) on CPU is enough for LLM smoke tests.

## 3. Expected throughput (to verify)

| Setup | Model | Est. decisions/min per PC |
|---|---|---|
| 12 GB GPU, Ollama, `NUM_PARALLEL=4` | 7–8B Q5 | 20–40 |
| 24 GB GPU, vLLM | 7–8B | 80–150 |
| 24 GB GPU, Ollama | 14B Q4 | 10–20 |

With a 6-tick decision interval and 12 agents, a town needs ~2 decisions per tick; at 30 decisions/min this is ~4 s per tick — 1500 ticks ≈ 1.7 hours per run. M3 must measure real numbers on the lab GPUs and update this table; experiment sizes (agents, ticks, repeats) are set from it.

## 4. Software

| Software | Version | Where |
|---|---|---|
| OS | Windows 10/11 or Ubuntu 22.04+ (Linux required for vLLM) | all |
| NVIDIA driver + CUDA | driver ≥ 535 | town PCs |
| Python | 3.11 or 3.12 | all |
| uv (or pip + venv) | latest | all |
| Node.js | 20 LTS | all (desktop app) |
| Ollama | ≥ 0.5 | town PCs |
| vLLM | optional, pinned version | town PCs (Linux) |
| Git | any | all |

Main Python packages (pinned in lock file): pydantic 2, fastapi, uvicorn, websockets, httpx, sqlalchemy 2 (core), alembic, structlog, numpy, pandas, pyarrow, duckdb, networkx, scipy, scikit-learn, statsmodels, lifelines, hdbscan, pynacl, zeroconf, jinja2, pyyaml, hypothesis, pytest.

Renderer packages: react, vite, typescript, zustand, zod, chart and graph libraries ([README_VISUALIZATION](../06-desktop/README_VISUALIZATION.md)), electron, electron-builder, vitest, playwright.

## 5. Network

- All PCs on the same LAN subnet (wired); static IPs or DHCP reservations.
- Ports from [README_DEPLOYMENT](../07-operations/README_DEPLOYMENT.md) §7 open between the listed machines only.
- No internet needed during runs (local models). Internet only for installation and model downloads; all models are open-weight and run locally.
- Latency between PCs < 5 ms typical; bandwidth needs are small (< 1 Mbit/s per town).

## 6. LLM requirements

A model is usable for decisions if, in the `mas.models check` test:
- produces valid structured JSON for the decision schema ≥ 95% of the time (after 1 retry ≥ 99%),
- median latency ≤ 10 s for a typical decision prompt (~2–3k tokens in, ≤ 600 out),
- context window ≥ 8k tokens,
- licence allows research use.

Models (open-weight, 4-bit quantised): Qwen3 4B/8B/14B, Gemma 3 4B/12B, DeepSeek-R1 8B/14B, Phi-4 14B, Mistral 7B; embedding nomic-embed-text. Catalogue, VRAM needs and licences: [README_OPEN_MODELS](../02-agents/README_OPEN_MODELS.md). Final choice per experiment after the load and sensitivity tests.

## 7. Open questions

- Exact GPU models in the lab (fill in table when known).
- Whether all town PCs have identical GPUs — if not, `lockstep` or `round_sync` mode is required to keep towns comparable.
