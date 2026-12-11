# Open Models

**Status:** Implemented (M3: profile catalogue, `python -m mas.models` setup script, thinking handling; measured throughput per model is still to be filled in from lab runs)

## 1. Purpose and scope

Which language models the agents run on, how to install them on a town PC, and how to choose one for a GPU. The project uses **open-weight models only**, served on the lab's own machines. There is no paid or hosted API provider in the code or the configs.

How models are called (router, adapters, queueing, telemetry) is in [README_AGENT_MODEL_ROUTING](README_AGENT_MODEL_ROUTING.md). Hardware is in [README_SYSTEM_REQUIREMENTS](../01-project/README_SYSTEM_REQUIREMENTS.md), the model server service in [README_DEPLOYMENT](../07-operations/README_DEPLOYMENT.md).

Why open models only:
- **Reproducibility.** The exact weights are pinned by digest and recorded at run start (`model.profile_described`). A hosted model can change behind the same name.
- **No per-call cost.** Experiments need thousands of decisions per run and many repeats.
- **Privacy and independence.** Nothing leaves the lab network, and runs need no internet.
- **Inspectability.** Weights, licence and quantisation are known.

## 2. Concepts

- **Model profile.** One file in `configs/model_profiles/<id>.yaml`: the model, its server and the settings used to call it. Agents refer to profiles by `id`.
- **Family.** Models from the same maker and training line (`qwen3`, `gemma3`, `deepseek-r1`, `phi4`, `mistral`). Model family is an experimental variable.
- **Quantisation.** Weights stored at reduced precision. Ollama's default tags are 4-bit (`Q4_K_M`), which keeps 14B models within about 12 GB. Use the same quantisation in every condition of an experiment.
- **Reasoning ("thinking") model.** A model that writes hidden reasoning before its answer (Qwen3, DeepSeek-R1). See §5.
- **VRAM need.** The approximate GPU memory for the weights plus the context cache at the profile's `context_window`. These are estimates; confirm them with `python -m mas.models check` and the GPU monitor.

## 3. Model catalogue

| Profile | Ollama tag | Family | Size | Licence | VRAM (approx.) | Thinking | Notes |
|---|---|---|---|---|---|---|---|
| `qwen3-4b` | `qwen3:4b` | Qwen3 | 4B | Apache-2.0 | 4.5 GB | off | Default for 6 GB GPUs; strong JSON output for its size |
| `qwen3-8b` | `qwen3:8b` | Qwen3 | 8B | Apache-2.0 | 7.5 GB | off | |
| `qwen3-14b` | `qwen3:14b` | Qwen3 | 14B | Apache-2.0 | 12 GB | off | |
| `gemma3-4b` | `gemma3:4b` | Gemma 3 | 4B | Gemma Terms of Use | 5.5 GB | — | Includes a vision encoder, not used here |
| `gemma3-12b` | `gemma3:12b` | Gemma 3 | 12B | Gemma Terms of Use | 11 GB | — | |
| `deepseek-r1-8b` | `deepseek-r1:8b` | DeepSeek-R1 (distilled) | 8B | MIT | 7.5 GB | on | Slow: thinks before answering |
| `deepseek-r1-14b` | `deepseek-r1:14b` | DeepSeek-R1 (distilled) | 14B | MIT | 12 GB | on | |
| `phi4-14b` | `phi4:14b` | Phi-4 | 14B | MIT | 12 GB | — | Context up to 16k |
| `mistral-7b` | `mistral:7b` | Mistral | 7B | Apache-2.0 | 6.5 GB | — | Instruct v0.3; on 6 GB set `context_window: 4096` |
| `embed-nomic` | `nomic-embed-text` | Nomic Embed | 0.14B | Apache-2.0 | 0.5 GB | — | Embeddings for agent memory |

Licences: Qwen3, Mistral and Nomic Embed are Apache-2.0; DeepSeek-R1 and Phi-4 are MIT. Gemma 3 has open weights under the Gemma Terms of Use, which add use restrictions. Research use is allowed, but cite the terms in publications. Check each licence again before publishing a dataset.

### Extra profiles (newer models, `tier: extra`)

Ready to use, but not picked by `pull --recommended`, so the core catalogue stays stable across experiments. Use one with `--set population.model_assignment.profile=<id>` after `python -m mas.models pull <id>` and `check <id>`.

| Profile | Ollama tag | Size | Licence | VRAM (approx.) | Notes |
|---|---|---|---|---|---|
| `qwen3.5-4b` | `qwen3.5:4b` | 4B | Apache-2.0 | 4.5 GB | newer Qwen; fits 6 GB |
| `qwen3.5-9b` | `qwen3.5:9b` | 9B | Apache-2.0 | 8 GB | |
| `gemma4-12b` | `gemma4:12b` | 12B | not verified | 9 GB | read the licence on the model page before publishing |
| `gpt-oss-20b` | `gpt-oss:20b` | 20B (MoE) | Apache-2.0 | 15 GB | OpenAI open weights; always reasons (levels, not on/off) |
| `olmo3-7b` | `olmo-3:7b` | 7B | Apache-2.0 (check) | 6 GB | fully open: weights, data and training code |
| `mistral-nemo-12b` | `mistral-nemo:12b` | 12B | Apache-2.0 | 8.5 GB | 128k context |
| `phi4-mini` | `phi4-mini:3.8b` | 3.8B | MIT | 3.5 GB | smallest useful decision model |

### More open models that can be added

Any model in the Ollama library (or on Hugging Face, served by vLLM) that follows instructions and can produce JSON can be added as a profile (§10). The list below is from the Ollama library and a third-party summary of it, checked December 2026. Sizes are download sizes; licences marked "?" were not stated there. Check the model page before using a model in an experiment.

| Family | Ollama tags | Licence | Fits | Notes |
|---|---|---|---|---|
| Qwen 3.5 / 3.6 / 3.8 | `qwen3.5:0.8b … 122b`, `qwen3.6:27b`, `qwen3.6:35b`, `qwen3.8:27b` | Apache-2.0 | 27B ≈ 17 GB, 35B MoE ≈ 22 GB | thinking on/off |
| Qwen3 (other sizes) | `qwen3:0.6b`, `1.7b`, `30b` (MoE), `32b`, `235b` | Apache-2.0 | 30B MoE ≈ 18 GB | |
| Gemma 4 | `gemma4:e2b`, `e4b`, `12b`, `26b` (MoE, ≈ 18 GB), `31b` | not verified | e4b ≈ 4 GB | thinking |
| Gemma 3 (other sizes) | `gemma3:1b`, `27b` (≈ 17 GB); `gemma3n:e2b`, `e4b` | Gemma Terms of Use | | |
| gpt-oss | `gpt-oss:120b` (≈ 65 GB) | Apache-2.0 | multi-GPU / 80 GB | |
| DeepSeek-R1 | `deepseek-r1:1.5b`, `7b`, `32b` (≈ 19 GB), `70b` | MIT (8B: Qwen3 base) | | thinking |
| Mistral | `mistral-small3.2:24b` (≈ 14 GB), `magistral:24b` (thinking), `ministral-3:3b/8b/14b` | Apache-2.0 for Small/Magistral; Ministral ? | 24B: 16 GB GPU | |
| Phi-4 | `phi4-reasoning:14b`, `phi4-mini-reasoning:3.8b` | MIT | | reasoning variants |
| OLMo | `olmo-3:32b`, `olmo-3.1:32b`, `olmo2:7b`, `olmo2:13b` | Apache-2.0 | | fully open research models |
| Granite (IBM) | `granite4.2:3b/8b/30b`, `granite3.3:2b/8b` | Apache-2.0 | 8B ≈ 5.3 GB | |
| Llama | `llama3.1:8b`, `llama3.2:3b`, `llama3.3:70b`, `llama4` | Llama Community Licence (use restrictions) | | open weights but not an OSI licence |
| NVIDIA Nemotron | `nemotron-3-nano:4b/30b`, `nemotron-3.5-lightning:30b` | NVIDIA Open Model Licence | 30B MoE ≈ 25 GB | thinking |
| GLM | `glm-4.7-flash` (≈ 19 GB) | MIT | 24 GB GPU | thinking |
| LFM | `lfm2.5:8b` (≈ 5.2 GB), `24b` | LFM Open Licence | | |
| SmolLM2 | `smollm2:1.7b` | Apache-2.0 | tiny | too weak for decisions; tests only |

**Embedding models** (memory): `nomic-embed-text` (core, 768 dimensions), `mxbai-embed-large` (1024), `bge-m3` (1024, multilingual, 8k context), `qwen3-embedding:0.6b/4b/8b`, `snowflake-arctic-embed`, `all-minilm`, `granite-embedding`, `embeddinggemma`. Changing the embedding model changes memory retrieval, so keep it fixed within an experiment.

**Not usable here:** models tagged `cloud` in the Ollama library (Kimi, MiniMax, GLM-5.x, DeepSeek-V4, Mistral Large 4) run on someone else's servers, which the project does not allow. Models under non-commercial or research-only licences (e.g. CC-BY-NC) need a separate decision before use.

### Which models fit which GPU

| GPU memory | Models that fit (one at a time) | Suggested use |
|---|---|---|
| 6 GB (e.g. laptop RTX 3050) | `qwen3-4b`, `gemma3-4b` (tight), `mistral-7b` with 4k context | development, pilot runs with 10 agents |
| 8 GB | + `qwen3-8b`, `deepseek-r1-8b`, `mistral-7b` | small experiments |
| 12 GB | + `gemma3-12b`, and the 14B models with a shorter context | |
| 16 GB | + `qwen3-14b`, `deepseek-r1-14b`, `phi4-14b` at 8k context | main experiments |
| 24 GB+ | two models loaded at once, or vLLM with high concurrency | mixed-model conditions on one PC |

`python -m mas.models list` reads the GPU memory (`nvidia-smi`) and marks what fits. `pull --recommended` downloads the largest fitting model of each family plus the embedding model.

## 4. Setup on a town PC

```bash
# 1. Install Ollama (Linux; on Windows use the installer from ollama.com/download)
curl -fsSL https://ollama.com/install.sh | sh
# 2. Service settings (README_DEPLOYMENT §4): OLLAMA_HOST=127.0.0.1:11434, OLLAMA_NUM_PARALLEL=2..4,
#    OLLAMA_MAX_LOADED_MODELS=2, OLLAMA_KEEP_ALIVE=24h
# 3. See what fits, download, test
.venv/bin/python -m mas.models list
.venv/bin/python -m mas.models pull qwen3-4b embed-nomic          # or: pull --recommended
.venv/bin/python -m mas.models check qwen3-4b embed-nomic         # valid JSON? latency? digest?
# 4. Run a town on it; switch models with one override
.venv/bin/python -m mas.town --config configs/towns/town-a-llm.yaml --max-ticks 200
.venv/bin/python -m mas.town --config configs/towns/town-a-llm.yaml --db data/gemma.sqlite \
    --set population.model_assignment.profile=gemma3-4b --max-ticks 200
.venv/bin/python -m mas.town --config configs/towns/town-a-llm.yaml --report
# 5. Do traits change this model's choices?
.venv/bin/python -m mas.agents.sensitivity --profile qwen3-4b --repeats 10
# 6. Live gate for any profile
MAS_LIVE_PROFILE=qwen3-4b .venv/bin/python -m pytest -m llm -s tests/integration/test_llm_live.py
```

Mixed models in one town: `configs/agents/populations/mixed_traits.yaml` assigns `qwen3-8b` and `mistral-7b` 50/50. Both models must fit in memory together (`OLLAMA_MAX_LOADED_MODELS=2`); otherwise Ollama swaps them on every call and latency becomes a confound.

### Serving with vLLM instead of Ollama

For higher concurrency on a Linux PC with a large GPU, serve the Hugging Face weights with vLLM and point a profile at it (`provider: openai_compat`). For Qwen3 the `thinking` switch is passed as `chat_template_kwargs.enable_thinking`.

```yaml
model_profile:
  id: qwen3-8b-vllm
  role: decision
  provider: openai_compat
  endpoint: http://127.0.0.1:8000
  model: Qwen/Qwen3-8B
  family: qwen3
  params_b: 8.2
  license: Apache-2.0
  vram_gb: 20
  thinking: "off"
  max_concurrency: 16
```

## 5. Reasoning models and thinking

Qwen3 and DeepSeek-R1 can write reasoning (`<think>…</think>`) before the answer. That reasoning is chain-of-thought, and the project never stores it (AGENTS.md §4):
- the adapters remove it from the answer before validation (`mas/models/schema.py: strip_thinking`); Ollama's separate `thinking` field and vLLM's `reasoning_content` are dropped;
- it is not logged, stored, sent back to the model on a retry, or shown in the UI;
- the tokens it costs **are** counted in `completion_tokens`, because thinking makes decisions slower and slower agents act less often.

`thinking` in the profile: `"off"` asks the server not to think (Qwen3 default here, for speed), `"on"` lets it (DeepSeek-R1 default, as thinking is what distinguishes it), and `"default"` sends no switch (models without a thinking mode). Thinking on vs off is a possible experimental variable. Since it is part of the profile, it is in the config hash and the run manifest. Thinking models need a larger `max_output_tokens` (2048) and `timeout_s` (300).

In YAML, write `"on"` and `"off"` in quotes; bare `on`/`off` are read as booleans.

## 6. Data contracts

Profile fields (`ModelProfile` in `mas/contracts/config/sections.py`): `id`, `role` (`decision`, `embedding` or `utility`), `provider` (`ollama`, `openai_compat` or `mock`), `endpoint`, `model`, `digest`, `temperature`, `top_p`, `max_output_tokens`, `context_window`, `timeout_s`, `retries`, `structured_output` (`json_schema` or `none`), `thinking`, `max_concurrency`, `endpoint_max_concurrency`, `fallback_profile` and `api_key_env` (only for a secured lab server). Catalogue fields that are not sent to the server: `family`, `params_b`, `license`, `vram_gb`, `tier` (`core`: candidates for `pull --recommended`; `extra`: listed only).

## 7. Config keys

```yaml
model_profile:
  id: qwen3-4b
  role: decision
  provider: ollama
  endpoint: http://127.0.0.1:11434
  model: qwen3:4b
  family: qwen3
  params_b: 4.0
  license: Apache-2.0
  vram_gb: 4.5
  thinking: "off"
  temperature: 0.7
  max_output_tokens: 800
  context_window: 8192
  timeout_s: 120
  max_concurrency: 2
```

## 8. Events

- `model.profile_described`, at run start: model, digest, quantisation, context length, server version, and whether the model is available.
- `model.call_completed`, per call: tokens (including thinking tokens), latency, queue wait, success.

See [README_EVENT_PROTOCOL](../04-network/README_EVENT_PROTOCOL.md).

## 9. Interfaces and related documents

[README_AGENT_MODEL_ROUTING](README_AGENT_MODEL_ROUTING.md) (router), [README_AGENT_PERSONALITY](README_AGENT_PERSONALITY.md) §7 (trait sensitivity per model), [README_REPRODUCIBILITY](../07-operations/README_REPRODUCIBILITY.md) (digests in the manifest), [README_EXPERIMENT_PROTOCOL](../05-research/README_EXPERIMENT_PROTOCOL.md) (model as a condition).

## 10. Implementation notes

- `configs/model_profiles/*.yaml`: one file per model. Add a model by copying a profile, changing `id`, `model`, `family`, `params_b`, `license` and `vram_gb`, then running `check` and the sensitivity test.
- `mas/models/__main__.py` provides `list`, `pull` (Ollama `/api/pull`, with streamed progress) and `check` (a structured-output test call). It uses HTTP only, so it works the same on Linux and Windows.
- `mas/models/adapters/ollama.py` sends `think` when `thinking` is not `default`. `openai_compat.py` sends `chat_template_kwargs.enable_thinking`. Both strip thinking text.
- The contract has no hosted-API provider, so a profile naming one fails validation.

## 11. Acceptance criteria

- `python -m mas.models list` shows every profile with family, size, licence, VRAM need and fit for the detected GPU (tested).
- `pull` and `check` work against a running Ollama server and fail with a clear message when it is down (pull tested with a fake server; check reports `UNAVAILABLE`).
- Thinking text never reaches validation, events or storage (tested in `tests/unit/models/test_open_models.py`).
- For each model used in an experiment: the live gate and the trait sensitivity table have been run and their results recorded here.

## 12. Open questions

- Measured throughput (decisions per minute) and invalid-output rate per model on each lab GPU: fill in a table here after the pilot.
- Does Qwen3 with thinking on make different group-level outcomes than with thinking off? A candidate experiment.
- On 24 GB GPUs, should we use 8-bit builds (`q8_0` tags) for fidelity, or keep 4-bit everywhere so all PCs match? Default: 4-bit everywhere, for comparability.
