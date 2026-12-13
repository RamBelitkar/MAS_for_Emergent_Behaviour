"""Response validation, subjective state and memory (README_AGENT_LIFECYCLE §3, §9; README_AGENT_MEMORY)."""

from __future__ import annotations

import asyncio
import json
import time

import numpy as np
import pytest

from mas.agents.memory import Candidate, Embedder, MemorySystem
from mas.agents.mind import IdGen, ResponseValidator, apply_response, note_seen, observation_candidates
from mas.contracts.agent import (
    Goal,
    InboxItem,
    MindState,
    ModelResponse,
    ObservationPacket,
    OutcomeView,
    response_model_for,
)
from mas.contracts.config.sections import MemorySection
from mas.contracts.ids import new_id
from mas.models.router import InvalidOutput
from mas.rng import make_rng
from mas.storage.store import RunRow, TownStore
from tests.helpers import A1, A2, A3, make_engine, resolved

CFG = resolved(**{"population.count": 4}).config


def _id(prefix: str, n: int) -> str:
    return new_id(prefix, make_rng(99, prefix, n), 1_767_225_600_000)


MSG, PROP, GOAL = _id("msg", 1), _id("prop", 1), _id("goal", 1)


def _obs() -> ObservationPacket:
    obs = make_engine().observe(A1)
    return obs.model_copy(
        update={
            "inbox": [
                InboxItem(message_id=MSG, sender=A2, text="The orchard is full today.", channel="direct")
            ],
            "outcomes": [OutcomeView(proposal_id=PROP, result="rejected", reason="node_depleted")],
        }
    )


def _answer(**fields) -> str:
    base = {"decision": {"type": "wait", "intent_summary": "rest a bit"}}
    return json.dumps({**base, **fields})


def _validator(mind=None, memories=()):
    obs = _obs()
    return ResponseValidator(
        A1, response_model_for(obs.permitted_actions), obs, mind or MindState(agent_id=A1), memories
    )


# ---------------------------------------------------------------- validation
def test_valid_answer_with_evidence_from_the_observation():
    resp = _validator()(
        _answer(
            belief_updates=[
                {"op": "upsert", "proposition": "orchard is full", "confidence": 0.7, "evidence_refs": [MSG]}
            ]
        )
    )
    assert resp.belief_updates[0].evidence_refs == [MSG]


def test_belief_citing_evidence_not_received_is_rejected():
    unseen = _id("msg", 2)
    with pytest.raises(InvalidOutput, match="evidence_refs"):
        _validator()(
            _answer(
                belief_updates=[
                    {"op": "upsert", "proposition": "x", "confidence": 0.5, "evidence_refs": [unseen]}
                ]
            )
        )


def test_memory_ids_count_as_evidence_when_retrieved():
    rec_id = _id("mem", 1)
    mems = [_memory(rec_id)]
    resp = _validator(memories=mems)(
        _answer(
            belief_updates=[
                {"op": "upsert", "proposition": "x", "confidence": 0.5, "evidence_refs": [rec_id]}
            ]
        )
    )
    assert resp.cited_evidence() == {rec_id}


def test_unpermitted_action_unknown_goal_unknown_person_and_extra_fields_are_rejected():
    v = _validator()
    with pytest.raises(InvalidOutput):  # 'steal' is not in the permitted list (theft disabled)
        v(
            json.dumps(
                {
                    "decision": {
                        "type": "act",
                        "action": {"action_type": "steal", "parameters": {}},
                        "intent_summary": "x",
                    }
                }
            )
        )
    with pytest.raises(InvalidOutput, match="goal_id"):
        v(_answer(goal_updates=[{"op": "complete", "goal_id": GOAL}]))
    with pytest.raises(InvalidOutput, match="not met"):
        v(_answer(relationship_assessments=[{"agent_id": "agent-town-a-009", "trust": 0.5}]))
    with pytest.raises(InvalidOutput):
        v(_answer(mood="happy"))
    with pytest.raises(InvalidOutput):  # bad parameters for a permitted action
        v(
            json.dumps(
                {
                    "decision": {
                        "type": "act",
                        "action": {"action_type": "eat", "parameters": {"qty": 1}},
                        "intent_summary": "x",
                    }
                }
            )
        )
    with pytest.raises(InvalidOutput):
        v("I think I will rest.")


def test_message_sender_can_be_assessed():
    resp = _validator()(_answer(relationship_assessments=[{"agent_id": A2, "trust": 0.8}]))
    assert resp.relationship_assessments[0].agent_id == A2


# ---------------------------------------------------------------- applying answers
def _apply(mind, **fields):
    obs = _obs()
    resp = ModelResponse.model_validate(json.loads(_answer(**fields)))
    return apply_response(mind, resp, obs, 10, CFG, IdGen(1, "town-a", mind, 10))


def test_beliefs_upsert_retract_and_cap():
    mind = MindState(agent_id=A1)
    ev, _ = _apply(
        mind, belief_updates=[{"op": "upsert", "proposition": "Orchard is full", "confidence": 0.6}]
    )
    assert ev[0].event_type == "agent.belief_updated" and mind.beliefs[0].belief_id.startswith("blf-")
    _apply(mind, belief_updates=[{"op": "upsert", "proposition": "orchard  is FULL", "confidence": 0.9}])
    assert len(mind.beliefs) == 1 and mind.beliefs[0].confidence == 0.9  # same proposition, updated
    ev, _ = _apply(
        mind, belief_updates=[{"op": "retract", "proposition": "orchard is full", "confidence": 0}]
    )
    assert mind.beliefs == [] and ev[0].payload.retracted
    cap = CFG.lifecycle.beliefs.max_active
    many = [{"op": "upsert", "proposition": f"fact {i}", "confidence": i / 100} for i in range(cap + 2)]
    _, archived = _apply(mind, belief_updates=many)
    assert len(mind.beliefs) == cap and len(archived) == 2
    assert {b.proposition for b in mind.beliefs}.isdisjoint({"fact 0", "fact 1"})  # lowest confidence out


def test_goals_create_complete_and_cap():
    mind = MindState(agent_id=A1)
    ev, _ = _apply(mind, goal_updates=[{"op": "create", "description": "store food", "priority": 0.7}])
    gid = mind.goals[0].goal_id
    assert ev[0].event_type == "agent.goal_created" and gid.startswith("goal-")
    ev, _ = _apply(mind, goal_updates=[{"op": "complete", "goal_id": gid, "reason": "done"}])
    assert mind.goals == [] and ev[0].event_type == "agent.goal_completed"
    cap = CFG.lifecycle.goals.max_active
    ev, _ = _apply(
        mind,
        goal_updates=[
            {"op": "create", "description": f"g{i}", "priority": 0.1 + i / 10} for i in range(cap + 1)
        ],
    )
    assert len(mind.goals) == cap and ev[-1].event_type == "agent.goal_abandoned"
    assert "g0" not in {g.description for g in mind.goals}


def test_assessment_change_per_cycle_is_limited_and_plan_is_stored():
    mind = MindState(agent_id=A1)
    _apply(mind, relationship_assessments=[{"agent_id": A2, "trust": 0.9}])
    ev, _ = _apply(mind, relationship_assessments=[{"agent_id": A2, "trust": 0.0}])
    step = CFG.relationships.max_change_per_cycle
    assert mind.assessments[A2].trust == pytest.approx(0.9 - step)
    assert ev[0].event_type == "relationship.assessment_updated"
    ev, _ = _apply(mind, plan={"steps": ["go to orchard", "gather food"]})
    assert mind.plan.steps == ["go to orchard", "gather food"] and ev[0].event_type == "agent.state_updated"


def test_observation_candidates_mark_second_hand_information_and_failures():
    mind = MindState(agent_id=A1, intents={PROP: "gather food at the orchard"})
    note_seen(mind, _obs())
    cands = observation_candidates(_obs(), mind)
    told = next(c for c in cands if c.type == "social")
    assert told.source == f"told_by:{A2}" and A2 in told.entities
    failed = next(c for c in cands if c.type == "episodic")
    assert "gather food at the orchard" in failed.summary and "node_depleted" in failed.summary


def test_ids_are_unique_and_deterministic():
    a, b = MindState(agent_id=A1), MindState(agent_id=A1)
    ga, gb = IdGen(1, "town-a", a, 5), IdGen(1, "town-a", b, 5)
    assert [ga("goal"), ga("goal")] == [gb("goal"), gb("goal")] and len({ga("blf"), ga("blf")}) == 2


# ---------------------------------------------------------------- memory
def _memory(mid, **kw):
    from mas.contracts.agent import MemoryRecord

    base = dict(
        memory_id=mid,
        agent_id=A1,
        type="episodic",
        tick=1,
        summary="s",
        importance=0.5,
        confidence=0.9,
        source="own_experience",
        last_accessed_tick=1,
    )
    return MemoryRecord(**{**base, **kw})


def _system(**cfg) -> MemorySystem:
    return MemorySystem(MemorySection.model_validate(cfg), Embedder(None, None), 1, "town-a")


def _write(ms: MemorySystem, cands, tick=1, agent=A1):
    prepared, _ = asyncio.run(ms.prepare(cands))
    return ms.insert(agent, prepared, tick)


def test_write_scores_dedupes_and_drops_unimportant():
    ms = _system()
    ev, created, total = _write(ms, [Candidate("Tomas sold me bread at the market", "episodic", 0.6)])
    assert len(created) == 1 and ev[0].event_type == "memory.created" and total > 0
    _, again, _ = _write(ms, [Candidate("Tomas sold me bread at the market", "episodic", 0.6)])
    assert again == [] and ms.bank(A1).records[created[0]].access_count == 1  # duplicate strengthens
    ms_strict = _system(write={"min_importance": 0.9})
    _, none, _ = _write(ms_strict, [Candidate("small detail", "episodic", 0.1)])
    assert none == []


def test_social_memory_mentions_agent_and_counts_as_salient():
    ms = _system()
    _, created, _ = _write(ms, [Candidate(f"{A2} promised me wood", "social", 0.3)])
    rec = ms.bank(A1).records[created[0]]
    assert A2 in rec.entities and rec.importance > 0.3 * 0.4 + 0.2  # social weight added


def test_retrieval_prefers_relevant_and_includes_present_agents():
    ms = _system(retrieval={"k": 2, "k_social": 1})
    _write(ms, [Candidate("the river floods in spring near the fields", "semantic", 0.5)], tick=1)
    _write(ms, [Candidate("stone is found at the quarry hills", "semantic", 0.5)], tick=2)
    _write(ms, [Candidate(f"{A3} owes me two coins", "social", 0.5)], tick=3)
    got, _ = asyncio.run(ms.retrieve(A1, "where to find stone quarry", set(), {A3}, now=4))
    summaries = [m.summary for m in got]
    assert any("quarry" in s for s in summaries) and any(A3 in s for s in summaries)
    assert len(got) == 2


def test_memories_survive_a_store_round_trip_and_retrieve_the_same(tmp_path):
    ms = _system()
    for i, text in enumerate(["bread costs three coins", "wood is at the forest", "Tomas is friendly"]):
        _write(ms, [Candidate(text, "semantic", 0.5)], tick=i + 1)
    store = TownStore(tmp_path / "m.sqlite")
    recs, vecs = ms.take_dirty()
    run = RunRow("run-x", "town-a", 1, "h", "running", 3, 0, 0, {}, "h")
    store.commit([], run, None, recs, vecs)
    assert ms.take_dirty() == ([], [])
    fresh = _system()
    fresh.load(store.memories(), store.vectors())
    q = "how much does bread cost"
    a, _ = asyncio.run(ms.retrieve(A1, q, set(), set(), now=5))
    b, _ = asyncio.run(fresh.retrieve(A1, q, set(), set(), now=5))
    assert [m.memory_id for m in a] == [m.memory_id for m in b]
    store.close()


def test_forgetting_archives_low_scores_and_enforces_cap():
    ms = _system(forgetting={"threshold": 0.2, "max_memories": 3}, retrieval={"half_life_ticks": 10})
    for i in range(6):
        _write(ms, [Candidate(f"distinct event number {i} with words {'x' * i}", "episodic", 0.4)], tick=i)
    ev = ms.forget(now=200)
    assert ev and all(e.event_type == "memory.forgotten" for e in ev)
    assert len(ms.bank(A1).active()) <= 3
    assert all(
        m.archived for m in ms.bank(A1).records.values() if m.memory_id in {e.payload.memory_id for e in ev}
    )


def test_retrieval_is_fast_with_500_memories():
    ms = _system()
    rng = np.random.default_rng(0)
    bank = ms.bank(A1)
    for i in range(500):
        mid = _id("mem", 1000 + i)
        bank.records[mid] = _memory(mid, summary=f"memory {i}", entities=[A2] if i % 7 == 0 else [])
        v = rng.normal(size=64).astype(np.float32)
        bank.vectors[mid] = v / np.linalg.norm(v)
    asyncio.run(ms.retrieve(A1, "warm up", set(), {A2}, now=600))
    started = time.perf_counter()
    got, _ = asyncio.run(ms.retrieve(A1, "where is the food", {A2}, {A2}, now=600))
    assert len(got) == 8 and (time.perf_counter() - started) < 0.05


def test_goal_in_mind_is_listed_in_validator():
    mind = MindState(agent_id=A1, goals=[Goal(goal_id=GOAL, description="x", priority=0.5, created_tick=1)])
    resp = _validator(mind)(
        _answer(goal_updates=[{"op": "complete", "goal_id": GOAL}], plan={"goal_id": GOAL, "steps": ["a"]})
    )
    assert resp.goal_updates[0].goal_id == GOAL
