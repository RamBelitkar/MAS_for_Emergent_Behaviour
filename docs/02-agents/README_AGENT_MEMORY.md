# Agent Memory

**Status:** Implemented (M3)

## 1. Purpose and scope

How agents remember: what is stored, how it is scored, how relevant memories are retrieved for a decision, how memories are summarised and forgotten. Memory gives agents continuity and is a main driver of individual differences over time.

## 2. Memory layers

| Layer | Contents | Lifetime | Stored in |
|---|---|---|---|
| **Working memory** | current plan, last N observations and outcomes, open conversations | a few cycles | agent state row (JSON) |
| **Episodic** | experiences: "I traded with Tomas, he gave less than promised" | long; can be forgotten | `memories` table |
| **Semantic** | facts and lessons: "the orchard is empty in winter" | long | `memories` table |
| **Social** | per-agent history: interactions, promises, reputation heard from others | long | `memories` (type `social`) + objective counters in `relationships` |
| **Commitments** | promises made and received, with due tick | until fulfilled/broken | `commitments` table |
| **Reflections** | higher-level summaries made from other memories | long | `memories` (type `reflection`) |

## 3. Memory record

<!-- contract: MemoryRecord -->
```json
{
  "memory_id": "mem-01JF3ZQ8K7R5JZCS6K0DT7M1EV",
  "agent_id": "agent-town-a-014",
  "type": "episodic",
  "tick": 412,
  "summary": "Tomas sold me 2 food for 6 coins, more than last week.",
  "entities": ["agent-town-a-006", "resource:food"],
  "importance": 0.55,
  "confidence": 0.9,
  "source_event_ids": ["evt-01JF3ZQ8K7ZCS6K0DT7M1EV8N2"],
  "source": "own_experience",
  "embedding_ref": "vec-01JF3ZQ8K76K0DT7M1EV8N2FW9",
  "last_accessed_tick": 412,
  "access_count": 0,
  "derived_from": []
}
```
`source` is one of `own_experience`, `told_by:<agent_id>`, `public_board`, `reflection`. Second-hand information is marked as such; this lets the observer trace how information (and errors) spread.

## 4. Writing memories

Candidates come from (a) the model's `memory_candidates`, (b) automatic rules for important events (being robbed, a broken promise, a successful trade, a vote result).

Importance score (0–1):
```
importance = clip( w1·importance_hint            # model's suggestion
                 + w2·novelty                    # 1 - max similarity to existing memories
                 + w3·consequence                # magnitude of resource/need change
                 + w4·social_salience            # involves a known agent / commitment
                 , 0, 1 )
```
Weights in config. Candidates below `min_importance` are dropped. Duplicates (similarity > `dedupe_threshold`) increase `access_count` of the existing memory instead.

## 5. Retrieval

For each decision, retrieve up to `k` memories (default 8):
```
score = α·recency + β·relevance + γ·importance + δ·entity_match
recency   = 0.5 ** ((now - last_accessed_tick) / half_life)
relevance = cosine(embedding(query), embedding(memory))
query     = situation summary built from the observation (location, nearby agents, inbox, active goals)
entity_match = 1 if memory mentions an entity present in the observation
```
Social memories about agents present in the observation are always included (up to `k_social`). Commitments due within `commitment_window` ticks are always included.

Embeddings: a small local embedding model via the same model server (e.g. `nomic-embed-text` on Ollama), configured as a model profile with `role: embedding`. Vectors are stored in SQLite (`memory_vectors`, float32 blob); brute-force cosine is enough for thousands of memories per agent. The embedding model name is in the manifest.

## 6. Reflection

Every `reflection_interval` cycles (or when the sum of new memory importance passes `reflection_threshold`), one model call receives the most important recent memories and returns ≤ 3 reflections ("Tomas raises prices when food is scarce"). Reflections cite their source memory IDs (`derived_from`), which must exist.

## 7. Forgetting

Every `forget_every_ticks`:
- Memories with `importance·recency < forget_threshold` and `access_count == 0` for a long time are archived (`memory.forgotten`; kept in the database for research, invisible to the agent).
- Per-agent cap `max_memories`; lowest-score archived first. Commitments are never forgotten until resolved.

Memory size is an experimental variable (`memory.profile: small|normal|large`).

## 8. What other agents can do

Nothing directly. An agent cannot read or edit another agent's memory. Information passes only through messages and observable actions. A message received becomes a memory with `source: told_by:<id>` if stored.

## 9. Config keys

```yaml
memory:
  profile: normal
  retrieval: { k: 8, k_social: 3, half_life_ticks: 200, weights: { recency: 1, relevance: 1, importance: 1, entity: 0.5 } }
  write: { min_importance: 0.25, dedupe_threshold: 0.92, weights: { hint: 0.4, novelty: 0.2, consequence: 0.25, social: 0.15 } }
  reflection: { interval_cycles: 10, threshold: 3.0, max_per_reflection: 3 }
  forgetting: { every_ticks: 100, threshold: 0.05, max_memories: 500 }
  embedding_profile: embed-nomic
```

## 10. Events

`memory.created`, `memory.reflected`, `memory.forgotten`, `memory.retrieved` (observer-only, IDs only; optional via `log_retrievals`).

## 11. Implementation notes

`mas/agents/memory.py` — `MemorySystem` (write, retrieve, touch, forget) and `Embedder` (router call with the embedding profile; cache by text hash, bounded LRU). Reflection is in `mas/agents/llm.py`. Records and vectors are stored in the town store's `memories` and `memory_vectors` tables, upserted in the same transaction as the tick that changed them ([README_DATABASE](../07-operations/README_DATABASE.md) §7a).

M3 details:
- Writing is split: embeddings are computed during the decision cycle; dedupe, scoring and storing happen when the cycle is collected, so memory changes are committed together with their `memory.created` events.
- Without `embedding_profile` a deterministic hashed bag-of-words vector (64 dimensions) is used, so tests and mock runs need no model. If the embedding server fails, the memory is stored without a vector (relevance 0).
- Automatic candidates: every delivered message (type `social`, source `told_by:<sender>`) and every non-accepted outcome of the agent's own proposals (type `episodic`, with the intent it had). Beliefs pushed out by `lifecycle.beliefs.max_active` become `semantic` memories.
- `source_event_ids` stays empty for now (event IDs are assigned after the cycle); provenance is the `source` field plus the tick.
- Not yet: commitment memories and the "commitments due soon are always included" rule (commitments are world objects; they reach the agent in M4 with relationships). Checkpoints do not contain memories, so restoring an *older* checkpoint is not supported for LLM runs yet; resuming the current run is.

## 12. Acceptance criteria

- After a restart, an agent retrieves the same memories for the same query.
- An agent's memory never contains information it did not observe, receive, or derive (checked by tracing `source_event_ids`/`derived_from`).
- Retrieval for one decision takes < 50 ms with 500 memories.

## 13. Open questions

- Whether to let agents deliberately "remember to tell someone" (a memory type that triggers communication), or leave it to goals.
