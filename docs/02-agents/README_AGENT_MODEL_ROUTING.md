# Agent Model Routing

**Status:** Implemented (M3: `ollama`, `openai_compat`, `mock`; open-weight models only, see [README_OPEN_MODELS](README_OPEN_MODELS.md))

## 1. Purpose and scope

How each agent is connected to a language model: model profiles, provider adapters, assignment of models to agents, GPU request queueing, fallbacks and telemetry. The agent's identity is independent of its model ([README_AGENT_ROLES_AND_WORKING](README_AGENT_ROLES_AND_WORKING.md) §3).

## 2. Concepts

- **Model profile** — named config: provider, endpoint, model, inference settings, limits.
- **Adapter** — code that talks to one provider API and returns a validated response.
- **Router** — picks the profile for a request, enforces concurrency, retries, falls back, records telemetry.
- **Role of a profile** — `decision` (agent decisions), `embedding` (memory vectors), `utility` (summaries, subagents).

## 3. Target hardware

Town PCs have GPUs. Expected setups (to be confirmed by measurement, see [README_SYSTEM_REQUIREMENTS](../01-project/README_SYSTEM_REQUIREMENTS.md)):

| GPU VRAM | Suggested models (quantised Q4/Q5) | Notes |
|---|---|---|
| 6 GB | 4B (Qwen3 4B, Gemma 3 4B) | development, pilots |
| 8–12 GB | 7–8B (Qwen3 8B, DeepSeek-R1 8B, Mistral 7B), Gemma 3 12B | one model loaded |
| 16–24 GB | 14B (Qwen3 14B, Phi-4 14B, DeepSeek-R1 14B) or two 7–8B models | |
| ≥ 24 GB with vLLM | 7–14B with high concurrency | best throughput |

Model choice is an experimental variable; the router must allow any mix. The catalogue, licences and setup script are in [README_OPEN_MODELS](README_OPEN_MODELS.md).

## 4. Providers

| Provider | Adapter | Structured output | Notes |
|---|---|---|---|
| `ollama` | `/api/chat` | `format: <json schema>` | default; easy model management |
| `openai_compat` | `/v1/chat/completions` | `response_format: json_schema` (vLLM guided decoding) | vLLM, llama.cpp server, LM Studio on lab machines |
| `mock` | in-process | always valid | tests |

All adapters implement:
```python
class ModelAdapter(Protocol):
    async def generate(self, req: GenerateRequest) -> GenerateResult: ...
    async def embed(self, texts: list[str]) -> list[list[float]]: ...
    async def describe(self) -> ModelInfo:   # name, digest/version, context length
```
`GenerateRequest` carries messages, JSON schema, temperature, top_p, seed (if supported), max tokens, timeout.

## 5. Assignment strategies

Set in the population config (`model_assignment`):

| Strategy | Meaning |
|---|---|
| `single` | all agents use one profile |
| `weighted` | sample per agent with weights (seeded) |
| `per_role` | map role → profile |
| `per_town` | all agents of a town use the town's profile |
| `explicit` | listed per agent |

The assignment is saved in the population file and the manifest. Changing an agent's model mid-run is allowed only through an operator/experiment action and is logged (`agent.model_changed`).

## 6. Queueing and concurrency

- Per profile: `asyncio.Semaphore(max_concurrency)`.
- Per endpoint (several profiles can share one server): a second semaphore `endpoint_max_concurrency`.
- Requests wait in a priority queue: urgent decisions first, then the most-deferred agents.
- Ollama: set `OLLAMA_NUM_PARALLEL` and `OLLAMA_MAX_LOADED_MODELS` on the PC to match the config; the router checks at start-up (`describe`) and warns on mismatch.

## 7. Retries and fallback

```text
attempt 1 → validation error? → attempt 2 with the error message appended → … up to retries
timeout/connection error → backoff (1s, 2s, 4s) → retries
all failed → fallback_profile (if configured and allowed by experiment) else decision = wait
```
Fallback to a different model changes the experiment, so `fallback_profile` is `null` by default in research configs and every fallback use is logged.

## 8. Reproducibility

At run start the router records for each profile: provider, model name, **digest** (Ollama model digest / vLLM model revision), quantisation, server version, settings. Seeds are passed when the provider supports them; results are still not guaranteed identical (GPU nondeterminism), so repeats are used ([README_REPRODUCIBILITY](../07-operations/README_REPRODUCIBILITY.md)).

## 9. Telemetry

`model.call_completed` for every call: agent, profile, purpose (decision/reflection/subagent/embedding), prompt and completion tokens, latency, queue wait, attempt, success, error class. The observer reports latency and invalid-output rate per model, because both can change behaviour (slow models act less often).

## 10. Config

One profile per file, `configs/model_profiles/<id>.yaml`; a town or population refers to profiles by `id`.

```yaml
# configs/model_profiles/qwen3-8b.yaml
model_profile:
  id: qwen3-8b
  role: decision
  provider: ollama
  endpoint: http://127.0.0.1:11434
  model: qwen3:8b
  family: qwen3
  params_b: 8.2
  license: Apache-2.0
  vram_gb: 7.5
  thinking: "off"               # "default" | "off" | "on"; thinking text is never stored
  temperature: 0.7
  max_output_tokens: 800
  context_window: 8192
  timeout_s: 120
  retries: 2
  max_concurrency: 4
  fallback_profile: null
```

```yaml
# configs/model_profiles/embed-nomic.yaml
model_profile:
  id: embed-nomic
  role: embedding
  provider: ollama
  endpoint: http://127.0.0.1:11434
  model: nomic-embed-text
```

## 11. Implementation notes

`mas/models/` — `router.py` (`ModelRouter.generate/embed/describe`), `adapters/ollama.py`, `adapters/openai_compat.py`, `adapters/mock.py`, `schema.py` (`inline_refs`, `extract_json`). HTTP via one pooled `httpx.AsyncClient` per profile. Request/response shapes are contracts in `mas/contracts/models.py` (`GenerateRequest`, `GenerateResult`, `ModelInfo`, `CallRecord`).

M3 details:
- Two retry budgets: the profile's `retries` covers transport failures (timeout, refused connection, HTTP 5xx) with backoff; `agent_runtime.retries` covers invalid answers. HTTP 4xx is not retried.
- The router returns a `CallRecord` per attempt; the agent runtime writes them as `model.call_completed` (purposes `decision`, `reflection`, `embedding`, `subagent:<name>`).
- At run start `describe()` asks each profile's server for model digest, quantisation, context length and server version and logs `model.profile_described`; a missing model is logged as unavailable. The run manifest (M8) will copy these.
- Each call carries a seed derived from (run seed, town, agent, purpose, tick).
- The mock provider's default responder reads the prompt's JSON blocks and gives simple valid answers; tests inject their own responders. It is for tests and dry runs only.
- `thinking`: Ollama gets `think: true|false`, `openai_compat` gets `chat_template_kwargs.enable_thinking`; `"default"` sends nothing. Both adapters strip `<think>…</think>` before validation (`schema.strip_thinking`), so reasoning text is never validated, logged or stored; its tokens are still counted.
- There is no paid or hosted provider; `ModelProfile.provider` accepts only `ollama`, `openai_compat` and `mock`.
- Not yet: the start-up check of `OLLAMA_NUM_PARALLEL`, adapting observation size to a model's context window.

## 12. Acceptance criteria

- Switching a population from `single` to `weighted` needs only a config change.
- With the server stopped, calls fail cleanly and agents `wait`; nothing crashes.
- Model digests appear in the run manifest.
- Load test: N agents × M decisions; report throughput (decisions/min) per GPU for the chosen models.

## 13. Open questions

- Context budget per model: smaller-context models need shorter observations. Should the observation builder adapt per model (a confound) or use the minimum across models (fairer)? Default: minimum across models in the run.
