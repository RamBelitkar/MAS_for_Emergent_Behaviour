"""Agent memory: write, score, retrieve, forget (README_AGENT_MEMORY).

Writing is split in two so that memory only changes when the town commits:
``prepare`` (async: embeddings) runs inside the decision cycle, ``insert`` (sync: dedupe,
score, store) runs when the cycle's result is collected. Changed records are handed to the
town store through ``take_dirty`` and written in the same transaction as the tick's events.

Embeddings come from the configured embedding profile; without one, a deterministic hashed
bag-of-words vector is used (no model needed, good enough for tests and dry runs).
"""

from __future__ import annotations

import hashlib
import re
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass, field

import numpy as np

from mas.contracts.agent import MemoryRecord, MemoryType
from mas.contracts.config.sections import MemorySection
from mas.contracts.events.catalogue import MemoryCreated, MemoryForgotten, MemoryReflected, Payload
from mas.contracts.events.emitted import Emitted, agent_actor, agent_subject
from mas.contracts.ids import SIM_EPOCH_MS, new_id
from mas.contracts.models import CallRecord
from mas.models.adapters.mock import hashed_embedding
from mas.models.router import ModelRouter
from mas.rng import make_rng

_AGENT_RE = re.compile(r"\bagent-town-[a-z0-9-]+-\d{3,}\b")
Vector = np.ndarray


@dataclass
class Candidate:
    summary: str
    type: MemoryType
    importance_hint: float = 0.5
    entities: list[str] = field(default_factory=list)
    source: str = "own_experience"
    consequence: float = 0.0
    derived_from: list[str] = field(default_factory=list)
    confidence: float = 0.9


@dataclass
class Prepared:
    candidate: Candidate
    vector: Vector | None


@dataclass
class MemoryBank:
    agent_id: str
    records: dict[str, MemoryRecord] = field(default_factory=dict)
    vectors: dict[str, Vector] = field(default_factory=dict)  # memory_id -> unit vector

    def active(self) -> list[MemoryRecord]:
        return [m for m in self.records.values() if not m.archived]


def _event(agent_id: str, event_type: str, payload: Payload) -> Emitted:
    return Emitted(
        event_type,
        payload,
        actor=agent_actor(agent_id),
        subject=agent_subject(agent_id),
        visibility="private",
    )


def _unit(v: Iterable[float]) -> Vector:
    a = np.asarray(list(v), dtype=np.float32)
    n = float(np.linalg.norm(a))
    return a / n if n > 0 else a


class Embedder:
    """Embedding calls with a cache by text; the hashed fallback when no profile is configured."""

    def __init__(self, router: ModelRouter | None, profile_id: str | None, cache_size: int = 20_000) -> None:
        self.router = router
        self.profile_id = profile_id
        self.cache: OrderedDict[str, Vector] = OrderedDict()  # least recently used first
        self.cache_size = cache_size

    @property
    def model_name(self) -> str:
        if self.router is not None and self.profile_id:
            return self.router.profiles[self.profile_id].model
        return "hashed-bow-64"

    async def embed(self, texts: list[str]) -> tuple[list[Vector | None], list[CallRecord]]:
        keys = [hashlib.sha256(t.encode()).hexdigest() for t in texts]
        missing = sorted({k: t for k, t in zip(keys, texts, strict=True) if k not in self.cache}.items())
        records: list[CallRecord] = []
        if missing:
            if self.router is None or not self.profile_id:
                for k, t in missing:
                    self.cache[k] = _unit(hashed_embedding(t))
            else:
                vectors, records = await self.router.embed(self.profile_id, [t for _, t in missing])
                if vectors is not None:
                    for (k, _), v in zip(missing, vectors, strict=True):
                        self.cache[k] = _unit(v)
        out: list[Vector | None] = []
        for k in keys:
            hit = self.cache.get(k)
            if hit is not None:
                self.cache.move_to_end(k)
            out.append(hit)
        while len(self.cache) > self.cache_size:
            self.cache.popitem(last=False)
        return out, records


class MemorySystem:
    def __init__(self, cfg: MemorySection, embedder: Embedder, seed: int, town_id: str) -> None:
        self.cfg = cfg
        self.embedder = embedder
        self.seed = seed
        self.town_id = town_id
        self.banks: dict[str, MemoryBank] = {}
        self._dirty: set[tuple[str, str]] = set()  # (agent_id, memory_id)
        self._dirty_vectors: set[tuple[str, str]] = set()

    def bank(self, agent_id: str) -> MemoryBank:
        return self.banks.setdefault(agent_id, MemoryBank(agent_id))

    # ------------------------------------------------------------------ persistence
    def load(self, records: Iterable[MemoryRecord], vectors: dict[str, Vector]) -> None:
        for m in records:
            b = self.bank(m.agent_id)
            b.records[m.memory_id] = m
            if m.embedding_ref and m.embedding_ref in vectors:
                b.vectors[m.memory_id] = vectors[m.embedding_ref]

    def adopt(self, records: Iterable[MemoryRecord]) -> None:
        """Memories that arrived with a migrating agent: kept and written at the next commit."""
        for m in records:
            self.bank(m.agent_id).records[m.memory_id] = m
            self._dirty.add((m.agent_id, m.memory_id))

    def take_dirty(self) -> tuple[list[MemoryRecord], list[tuple[str, str, bytes]]]:
        """Changed records and new vectors ``(vector_id, memory_id, float32 bytes)`` since the last call."""
        recs = [self.banks[a].records[m] for a, m in sorted(self._dirty)]
        vecs = []
        for a, m in sorted(self._dirty_vectors):
            rec = self.banks[a].records[m]
            assert rec.embedding_ref is not None
            vecs.append((rec.embedding_ref, m, self.banks[a].vectors[m].astype(np.float32).tobytes()))
        self._dirty.clear()
        self._dirty_vectors.clear()
        return recs, vecs

    # ------------------------------------------------------------------ write
    async def prepare(self, candidates: list[Candidate]) -> tuple[list[Prepared], list[CallRecord]]:
        if not candidates:
            return [], []
        vectors, records = await self.embedder.embed([c.summary for c in candidates])
        return [Prepared(c, v) for c, v in zip(candidates, vectors, strict=True)], records

    @staticmethod
    def _sims(bank: MemoryBank, vec: Vector | None) -> tuple[float, str | None]:
        if vec is None:
            return 0.0, None
        best, best_id = -1.0, None
        for mid, v in bank.vectors.items():
            if bank.records[mid].archived or v.shape != vec.shape:
                continue
            s = float(np.dot(v, vec))
            if s > best:
                best, best_id = s, mid
        return (max(best, 0.0), best_id) if best_id else (0.0, None)

    def insert(
        self, agent_id: str, prepared: list[Prepared], tick: int
    ) -> tuple[list[Emitted], list[str], float]:
        """Dedupe, score and store; returns events, the new memory IDs and their total importance."""
        bank = self.bank(agent_id)
        w = self.cfg.write.weights
        events: list[Emitted] = []
        created: list[str] = []
        total = 0.0
        for p in prepared:
            c = p.candidate
            sim, sim_id = self._sims(bank, p.vector)
            if sim_id is not None and sim > self.cfg.write.dedupe_threshold and c.type != "reflection":
                old = bank.records[sim_id]
                bank.records[sim_id] = old.model_copy(update={"access_count": old.access_count + 1})
                self._dirty.add((agent_id, sim_id))
                continue
            novelty = 1.0 - sim if p.vector is not None else 0.5
            entities = sorted(set(c.entities) | set(_AGENT_RE.findall(c.summary)))
            social = 1.0 if any(e.startswith("agent-") and e != agent_id for e in entities) else 0.0
            importance = w.hint * c.importance_hint + w.novelty * novelty + w.consequence * c.consequence
            importance = float(min(max(importance + w.social * social, 0.0), 1.0))
            if importance < self.cfg.write.min_importance and c.type != "reflection":
                continue
            n = len(bank.records)
            rng = make_rng(self.seed, self.town_id, agent_id, "memory", n)
            ts = SIM_EPOCH_MS + tick * 1000
            mid = new_id("mem", rng, ts)
            vid = new_id("vec", rng, ts) if p.vector is not None else None
            rec = MemoryRecord(
                memory_id=mid,
                agent_id=agent_id,
                type=c.type,
                tick=tick,
                summary=c.summary[:300],
                entities=entities,
                importance=round(importance, 4),
                confidence=c.confidence,
                source=c.source,
                embedding_ref=vid,
                last_accessed_tick=tick,
                derived_from=c.derived_from,
            )
            bank.records[mid] = rec
            self._dirty.add((agent_id, mid))
            if p.vector is not None:
                bank.vectors[mid] = p.vector
                self._dirty_vectors.add((agent_id, mid))
            created.append(mid)
            total += rec.importance
            events.append(
                _event(
                    agent_id,
                    "memory.created",
                    MemoryCreated(memory_id=mid, memory_type=c.type, importance=rec.importance),
                )
            )
            if c.type == "reflection":
                events.append(
                    _event(
                        agent_id,
                        "memory.reflected",
                        MemoryReflected(memory_id=mid, derived_from=c.derived_from),
                    )
                )
        return events, created, total

    # ------------------------------------------------------------------ retrieve
    def _scores(
        self, bank: MemoryBank, mems: list[MemoryRecord], qvec: Vector | None, entities: set[str], now: int
    ) -> np.ndarray:
        rw = self.cfg.retrieval.weights
        half = self.cfg.retrieval.half_life_ticks
        recency = np.array([0.5 ** ((now - m.last_accessed_tick) / half) for m in mems])
        importance = np.array([m.importance for m in mems])
        entity = np.array([1.0 if entities.intersection(m.entities) else 0.0 for m in mems])
        relevance = np.zeros(len(mems))
        if qvec is not None:
            for i, m in enumerate(mems):
                v = bank.vectors.get(m.memory_id)
                if v is not None and v.shape == qvec.shape:
                    relevance[i] = max(float(np.dot(v, qvec)), 0.0)
        out: np.ndarray = (
            rw.recency * recency + rw.relevance * relevance + rw.importance * importance + rw.entity * entity
        )
        return out

    async def retrieve(
        self, agent_id: str, query: str, entities: set[str], present_agents: set[str], now: int
    ) -> tuple[list[MemoryRecord], list[CallRecord]]:
        bank = self.bank(agent_id)
        mems = sorted(bank.active(), key=lambda m: m.memory_id)
        if not mems:
            return [], []
        (qvec,), records = await self.embedder.embed([query])
        scores = self._scores(bank, mems, qvec, entities, now)
        order = sorted(range(len(mems)), key=lambda i: (-scores[i], mems[i].memory_id))
        k, k_social = self.cfg.retrieval.k, self.cfg.retrieval.k_social
        chosen: list[int] = [
            i for i in order if mems[i].type == "social" and present_agents.intersection(mems[i].entities)
        ][:k_social]
        for i in order:
            if len(chosen) >= k:
                break
            if i not in chosen:
                chosen.append(i)
        picked = sorted((mems[i] for i in chosen), key=lambda m: (m.tick, m.memory_id))
        return picked, records

    def touch(self, agent_id: str, memory_ids: Iterable[str], now: int) -> None:
        bank = self.bank(agent_id)
        for mid in memory_ids:
            old = bank.records.get(mid)
            if old is None:
                continue
            bank.records[mid] = old.model_copy(
                update={
                    "access_count": old.access_count + 1,
                    "last_accessed_tick": max(now, old.last_accessed_tick),
                }
            )
            self._dirty.add((agent_id, mid))

    def recent_important(self, agent_id: str, n: int) -> list[MemoryRecord]:
        mems = [m for m in self.bank(agent_id).active() if m.type != "reflection"]
        mems.sort(key=lambda m: (-m.tick, -m.importance, m.memory_id))
        top = sorted(mems[: n * 2], key=lambda m: (-m.importance, m.memory_id))[:n]
        return sorted(top, key=lambda m: (m.tick, m.memory_id))

    # ------------------------------------------------------------------ forget
    def forget(self, now: int) -> list[Emitted]:
        events: list[Emitted] = []
        fc = self.cfg.forgetting
        half = self.cfg.retrieval.half_life_ticks

        def score(m: MemoryRecord) -> float:
            return float(m.importance * 0.5 ** ((now - m.last_accessed_tick) / half))

        for aid in sorted(self.banks):
            bank = self.banks[aid]
            archive: list[tuple[str, str]] = []
            active = sorted(bank.active(), key=lambda m: m.memory_id)
            for m in active:
                if (
                    m.type != "commitment"
                    and m.access_count == 0
                    and now - m.tick > half
                    and score(m) < fc.threshold
                ):
                    archive.append((m.memory_id, "low_score"))
            gone = {mid for mid, _ in archive}
            rest = [m for m in active if m.memory_id not in gone and m.type != "commitment"]
            extra = len(rest) - fc.max_memories
            if extra > 0:
                rest.sort(key=lambda m: (score(m), m.memory_id))
                archive += [(m.memory_id, "cap_exceeded") for m in rest[:extra]]
            for mid, reason in archive:
                bank.records[mid] = bank.records[mid].model_copy(update={"archived": True})
                self._dirty.add((aid, mid))
                events.append(_event(aid, "memory.forgotten", MemoryForgotten(memory_id=mid, reason=reason)))  # type: ignore[arg-type]
        return events
