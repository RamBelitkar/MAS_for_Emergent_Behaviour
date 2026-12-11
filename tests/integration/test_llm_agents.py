"""LLM agents in a running town (M3 gate, README_AGENT_RUNTIME §11, README_AGENT_LIFECYCLE §9).

Uses the in-process mock provider so the full pipeline (prompts, structured output,
validation, retries, memory, reflection, telemetry, scheduling) runs without a GPU. The
same tests against a real model server are marked ``llm`` (tests/integration/test_llm_live.py).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections import defaultdict

import numpy as np

from mas.agents.llm import AgentContext, LLMAgent
from mas.agents.memory import Embedder, MemorySystem
from mas.contracts.agent import KnowledgeView, MindState, TradeOfferView, Traits
from mas.contracts.config.sections import ModelProfile
from mas.contracts.events import validate_event
from mas.contracts.ids import new_id
from mas.contracts.models import GenerateRequest, GenerateResult
from mas.models.adapters import MockAdapter, TransportError
from mas.models.adapters.mock import default_responder, prompt_text
from mas.models.router import ModelRouter
from mas.rng import make_rng
from mas.storage.store import TownStore
from mas.town.replay import verify
from mas.town.report import format_report, summarize
from mas.town.runtime import TownRuntime
from tests.helpers import A1, A2, make_engine, resolved

LLM = {"population.agent_kind": "llm", "population.count": 10, "clock.mode": "lockstep"}
WORDS = [
    "river",
    "orchard",
    "bread",
    "stone",
    "wood",
    "rain",
    "market",
    "coin",
    "smoke",
    "bell",
    "road",
    "gate",
    "hill",
    "field",
    "barn",
    "lamp",
    "rope",
    "cart",
    "well",
    "mill",
    "dog",
    "goat",
    "fence",
    "roof",
    "oven",
    "wheel",
    "boot",
    "cloak",
    "salt",
    "honey",
]


def varied(req: GenerateRequest) -> str:
    """Default mock answer, with distinct memory candidates so memory and reflection get exercised."""
    out = json.loads(default_responder(req))
    if "memory_candidates" in out:
        h = int.from_bytes(hashlib.sha256(prompt_text(req).encode()).digest()[:8], "little")
        rng = np.random.default_rng(h)
        words = " ".join(rng.choice(WORDS, 6, replace=False))
        out["memory_candidates"] = [
            {"summary": f"I noticed {words}", "type": "semantic", "importance_hint": 0.6}
        ]
    return json.dumps(out)


def factory(responder=varied, cls=MockAdapter):
    return lambda p: cls(p, responder)


def run_town(db, ticks, responder=varied, **sets):
    rt = TownRuntime.create(resolved(**{**LLM, **sets}), db, adapter_factory=factory(responder))
    asyncio.run(rt.run(max_ticks=ticks, tick_ms=0))
    rt.close()
    return TownStore(db, readonly=True)


def assert_one_decision_in_flight_per_agent(store):
    open_since: dict[str, int] = {}
    for env in store.events():
        if env.subject is None or env.subject.kind != "agent":
            continue
        aid = env.subject.id
        if env.event_type == "agent.observation_received":
            assert aid not in open_since, f"{aid} started a decision while one was in flight"
            open_since[aid] = env.simulation_tick
        elif env.event_type in ("agent.decision_proposed", "agent.decision_lost"):
            open_since.pop(aid, None)


def by_type(store, event_type):
    return list(store.events(types=[event_type]))


# ---------------------------------------------------------------- the gate run (mock provider)
def test_ten_llm_agents_run_200_ticks_unattended(tmp_path):
    store = run_town(tmp_path / "t.sqlite", 200)
    run = store.run()
    assert run is not None and run.tick == 200 and run.run_state == "stopped"
    seqs = store.sequences()
    assert seqs == list(range(1, len(seqs) + 1))
    types = defaultdict(int)
    for env in store.events():
        validate_event(env)
        types[env.event_type] += 1
    proposed = by_type(store, "agent.decision_proposed")
    assert len({e.payload["proposal"]["agent_id"] for e in proposed}) == 10
    assert all(e.payload["prompt_template_version"].startswith("decide-1") for e in proposed)
    calls = by_type(store, "model.call_completed")
    decision_calls = [c for c in calls if c.payload["purpose"] == "decision"]
    assert len(decision_calls) == len(proposed)  # one call per decision when the output is valid
    for c in calls:  # per-call latency and tokens are logged
        p = c.payload
        assert p["profile_id"] == "mock" and p["prompt_tokens"] > 0 and p["latency_ms"] >= 0 and p["success"]
    assert types["model.profile_described"] == 1
    assert types["memory.created"] > 0 and types["memory.reflected"] > 0 and types["agent.goal_created"] > 0
    assert_one_decision_in_flight_per_agent(store)

    created = {e.payload["memory_id"]: e.simulation_tick for e in by_type(store, "memory.created")}
    for e in by_type(store, "memory.reflected"):  # reflections cite memories that already existed
        assert all(created.get(m, 10**9) <= e.simulation_tick for m in e.payload["derived_from"])
    stored = {m.memory_id for m in store.memories()}
    assert stored == set(created) and all(m.embedding_ref for m in store.memories())

    report = verify(store, resolved(**LLM))
    assert report.ok, report.mismatches
    text = format_report(summarize(store))
    assert "profile mock" in text and "invalid model outputs: 0" in text
    store.close()


def test_same_seed_same_log_with_a_deterministic_model(tmp_path):
    def comparable(store):
        out = []
        for e in store.events():
            p = {k: v for k, v in e.payload.items() if k not in ("latency_ms", "queue_wait_ms")}
            out.append((e.simulation_tick, e.event_type, e.event_id, json.dumps(p, sort_keys=True)))
        return out

    a = run_town(tmp_path / "a.sqlite", 60)
    b = run_town(tmp_path / "b.sqlite", 60)
    assert comparable(a) == comparable(b)


# ---------------------------------------------------------------- invalid output
def flaky_output(req: GenerateRequest) -> str:
    """Invalid on the first attempt for about half the decisions; valid when corrected."""
    text = prompt_text(req)
    retry = "could not be used" in req.messages[-1].content
    if "decision" in (req.json_schema or {}).get("properties", {}) and not retry:
        h = hashlib.sha256(text.encode()).digest()[0]
        if h % 4 == 0:
            return "I think I will take some bread from my neighbour."
        if h % 4 == 1:
            return json.dumps(
                {
                    "decision": {
                        "type": "act",
                        "intent_summary": "x",
                        "action": {"action_type": "steal", "parameters": {"target": A2, "resource": "food"}},
                    }
                }
            )
    return varied(req)


def test_invalid_outputs_are_retried_recorded_and_never_executed(tmp_path):
    store = run_town(tmp_path / "t.sqlite", 80, flaky_output)
    invalid = by_type(store, "agent.decision_invalid")
    assert invalid and all(
        e.payload["attempt"] == 1 and e.payload["raw_output_hash"].startswith("sha256:") for e in invalid
    )
    assert any("steal" in e.payload["error"] for e in invalid)
    assert any("JSON" in e.payload["error"] for e in invalid)
    actions = {e.payload["proposal"]["action_type"] for e in by_type(store, "agent.decision_proposed")}
    assert "steal" not in actions
    assert not [e for e in store.events() if e.payload.get("action_type") == "steal"]
    failed_calls = [c for c in by_type(store, "model.call_completed") if c.payload["attempt"] == 2]
    assert len(failed_calls) == len(invalid)  # each invalid answer was retried once and then accepted
    store.close()


def test_persistently_invalid_output_falls_back_to_wait(tmp_path):
    store = run_town(tmp_path / "t.sqlite", 30, lambda req: "not json at all", **{"population.count": 3})
    proposed = by_type(store, "agent.decision_proposed")
    assert proposed and all(e.payload["proposal"]["action_type"] == "wait" for e in proposed)
    assert all("No usable decision" in e.payload["proposal"]["intent_summary"] for e in proposed)
    retries = resolved(**LLM).config.agent_runtime.retries
    assert len(by_type(store, "agent.decision_invalid")) == len(proposed) * (retries + 1)
    assert not by_type(store, "agent.state_updated")  # nothing subjective applied from invalid output
    store.close()


# ---------------------------------------------------------------- traits and history change choices
def _agent_setup(responder):
    cfg = resolved(**{**LLM, "population.count": 4}).config
    router = ModelRouter(cfg.model_profiles, factory(responder))
    memory = MemorySystem(cfg.memory, Embedder(router, None), 1, "town-a")
    ctx = AgentContext(cfg, router, memory, 1, "town-a")
    obs = make_engine().observe(A1)
    tx = new_id("tx", make_rng(3, "tx"), 1_767_225_600_000)
    obs = obs.model_copy(
        update={
            "open_trades": [
                TradeOfferView(
                    tx_id=tx, sender=A2, offer={"wood": 3}, request={"coins": 2}, expires_at_tick=20
                )
            ]
        }
    )
    knowledge = KnowledgeView(display_name="Ana", town_name="Ashford", role="resident.generalist")
    return ctx, memory, obs, knowledge, tx


def _decide(ctx, traits, obs, knowledge, mind=None):
    agent = LLMAgent(A1, "mock", traits, ctx)
    res = asyncio.run(agent.run_cycle(mind or MindState(agent_id=A1), obs, knowledge, 5))
    return res.proposal.action_type.value


def trait_sensitive(req):
    """A stand-in model that reacts to the risk-tolerance line in its prompt."""
    tx = json.loads(prompt_text(req).split("<observation>")[1].split("</observation>")[0])["open_trades"][0][
        "tx_id"
    ]
    accept = "risk tolerance: very high" in req.messages[0].content
    kind = "trade.accept" if accept else "trade.reject"
    return json.dumps(
        {
            "decision": {
                "type": "act",
                "intent_summary": kind,
                "action": {"action_type": kind, "parameters": {"tx_id": tx}},
            }
        }
    )


def history_sensitive(req):
    """A stand-in model that reacts to what the agent remembers about the trader."""
    text = prompt_text(req)
    tx = json.loads(text.split("<observation>")[1].split("</observation>")[0])["open_trades"][0]["tx_id"]
    kind = (
        "trade.reject"
        if "cheated me" in text.split("<memories>")[1].split("</memories>")[0]
        else "trade.accept"
    )
    return json.dumps(
        {
            "decision": {
                "type": "act",
                "intent_summary": kind,
                "action": {"action_type": kind, "parameters": {"tx_id": tx}},
            }
        }
    )


def test_agents_with_different_traits_get_different_prompts_and_can_choose_differently():
    ctx, _, obs, knowledge, _ = _agent_setup(trait_sensitive)
    bold = _decide(ctx, Traits(risk_tolerance=0.9), obs, knowledge)
    careful = _decide(ctx, Traits(risk_tolerance=0.1), obs, knowledge)
    assert (bold, careful) == ("trade.accept", "trade.reject")


def test_agents_with_different_histories_can_choose_differently():
    from mas.agents.memory import Candidate

    ctx, memory, obs, knowledge, _ = _agent_setup(history_sensitive)
    fresh = _decide(ctx, Traits(), obs, knowledge)
    prepared, _ = asyncio.run(
        memory.prepare([Candidate(f"{A2} cheated me in a trade of wood", "social", 0.9)])
    )
    memory.insert(A1, prepared, 4)
    burned = _decide(ctx, Traits(), obs, knowledge, MindState(agent_id=A1, known_agents={A2: "Tomas"}))
    assert (fresh, burned) == ("trade.accept", "trade.reject")


# ---------------------------------------------------------------- server down
class Switchable(MockAdapter):
    down = True

    async def generate(self, req):
        if Switchable.down:
            raise TransportError("connection", "refused")
        return await super().generate(req)


def test_model_server_down_pauses_only_decisions(tmp_path):
    Switchable.down = True
    cfg = resolved(**LLM).config
    router = ModelRouter(cfg.model_profiles, factory(cls=Switchable), sleep=lambda s: asyncio.sleep(0))
    rt = TownRuntime.create(resolved(**LLM), tmp_path / "t.sqlite", router=router)
    backoff = cfg.agent_runtime.backoff_ticks

    async def drive():
        rt.run_state = "running"
        for t in range(1, 61):
            if t == 21:
                Switchable.down = False  # the server comes back
            await rt.astep()
        await rt.astop("done")

    asyncio.run(drive())
    rt.close()
    store = TownStore(tmp_path / "t.sqlite", readonly=True)
    assert store.run().tick == 60  # the clock never stopped
    world_down = [e for e in store.events() if e.simulation_tick <= 20 and e.event_type.startswith("world.")]
    assert world_down  # world processes kept going while the model was away
    lost = by_type(store, "agent.decision_lost")
    assert lost and all(e.payload["reason"] == "model_unavailable" for e in lost)
    assert by_type(store, "model.endpoint_unavailable")
    proposed = by_type(store, "agent.decision_proposed")
    assert proposed and min(e.simulation_tick for e in proposed) > 20  # decisions resume after recovery
    attempts = [c for c in by_type(store, "model.call_completed") if not c.payload["success"]]
    retries = cfg.model_profiles["mock"].retries
    assert len(attempts) <= 10 * (20 // backoff + 1) * (retries + 1)  # backoff limits the hammering
    store.close()


# ---------------------------------------------------------------- free-running clock
class Slow(MockAdapter):
    async def generate(self, req):
        await asyncio.sleep(0.03)
        return await super().generate(req)


def test_free_running_decisions_arrive_later_and_replay_still_verifies(tmp_path):
    sets = {**LLM, "clock.mode": "free_running", "population.count": 6}
    rt = TownRuntime.create(resolved(**sets), tmp_path / "t.sqlite", adapter_factory=factory(cls=Slow))
    asyncio.run(rt.run(max_ticks=60, tick_ms=10))
    rt.close()
    store = TownStore(tmp_path / "t.sqlite", readonly=True)
    proposed = [e.payload["proposal"] for e in by_type(store, "agent.decision_proposed")]
    assert any(p["submitted_tick"] > p["decision_started_tick"] for p in proposed)
    assert_one_decision_in_flight_per_agent(store)
    report = verify(store, resolved(**sets))
    assert report.ok, report.mismatches
    store.close()


def test_crash_with_decisions_in_flight_then_resume(tmp_path):
    sets = {**LLM, "clock.mode": "free_running", "population.count": 6}
    db = tmp_path / "t.sqlite"
    rt = TownRuntime.create(resolved(**sets), db, adapter_factory=factory(cls=Slow))

    async def until_crash():
        rt.run_state = "running"
        await rt.agent_runtime.describe()
        for _ in range(25):
            await rt.astep()
            await asyncio.sleep(0.005)
        in_flight = set(rt.agent_runtime.in_flight())
        rt.store.close()  # the process dies here: nothing more is written
        await rt.agent_runtime.aclose()
        return in_flight

    in_flight = asyncio.run(until_crash())
    assert in_flight, "the test needs decisions in flight at the crash"
    before = TownStore(db, readonly=True)
    crashed_at, memories = before.run().tick, len(before.memories())
    before.close()

    rt2 = TownRuntime.open(resolved(**sets), db, adapter_factory=factory(cls=Slow))
    assert rt2.tick == crashed_at
    assert sum(len(b.records) for b in rt2.agent_runtime.memory.banks.values()) == memories
    asyncio.run(rt2.run(max_ticks=crashed_at + 15, tick_ms=10))
    rt2.close()
    store = TownStore(db, readonly=True)
    lost = [e for e in by_type(store, "agent.decision_lost") if "restarted" in e.payload["reason"]]
    assert {e.subject.id for e in lost} == in_flight
    for env in store.events():
        validate_event(env)
    assert verify(store, resolved(**sets)).ok
    store.close()


# ---------------------------------------------------------------- subagent mode
def test_subagent_mode_one_proposal_per_cycle(tmp_path):
    store = run_town(tmp_path / "t.sqlite", 30, **{"lifecycle.mode": "subagents", "population.count": 4})
    purposes = {c.payload["purpose"] for c in by_type(store, "model.call_completed")}
    assert {
        "subagent:perceiver",
        "subagent:belief_updater",
        "subagent:goal_manager",
        "subagent:actor",
    } <= purposes
    proposed = by_type(store, "agent.decision_proposed")
    assert proposed and all(e.payload["prompt_template_version"].startswith("subagents-1") for e in proposed)
    observed = by_type(store, "agent.observation_received")
    assert len(proposed) + len(by_type(store, "agent.decision_lost")) == len(observed)
    store.close()


def broken_actor(req: GenerateRequest) -> str:
    props = set((req.json_schema or {}).get("properties", {}))
    if props == {"decision", "memory_candidates"}:  # the actor step only
        return "garbage"
    return varied(req)


def test_subagent_failure_falls_back_to_single_call(tmp_path):
    store = run_town(
        tmp_path / "t.sqlite", 20, broken_actor, **{"lifecycle.mode": "subagents", "population.count": 3}
    )
    proposed = by_type(store, "agent.decision_proposed")
    assert proposed and all(e.payload["prompt_template_version"].endswith("(fallback)") for e in proposed)
    assert any(c.payload["purpose"] == "decision" for c in by_type(store, "model.call_completed"))
    store.close()


def test_profile_concurrency_defers_decisions(tmp_path):
    # the mock profile allows 64 concurrent calls; a town-wide limit of 2 forces deferrals
    store = run_town(tmp_path / "t.sqlite", 30, **{"scheduler.max_concurrent_decisions": 2})
    deferred = by_type(store, "agent.decision_deferred")
    assert deferred and all(e.payload["model_profile_id"] == "mock" for e in deferred)
    per_tick = defaultdict(int)
    for e in by_type(store, "agent.observation_received"):
        per_tick[e.simulation_tick] += 1
    assert max(per_tick.values()) <= 2
    store.close()


def test_unknown_provider_is_refused_at_setup(tmp_path):
    from mas.world.setup import SetupError

    rt_sets = {**LLM}
    r = resolved(**rt_sets)
    r.config.model_profiles["mock"] = ModelProfile(id="mock", provider="anthropic", model="x")
    try:
        TownRuntime.create(r, tmp_path / "t.sqlite")
    except SetupError as exc:
        assert "no adapter" in str(exc)
    else:
        raise AssertionError("expected SetupError")


def test_generate_result_shape():
    assert GenerateResult(text="{}").prompt_tokens == 0


def test_retrievals_logged_only_when_configured(tmp_path):
    quiet = run_town(tmp_path / "a.sqlite", 40, **{"population.count": 3})
    assert not by_type(quiet, "memory.retrieved")
    logged = run_town(tmp_path / "b.sqlite", 40, **{"population.count": 3, "memory.log_retrievals": True})
    got = by_type(logged, "memory.retrieved")
    assert got and all(e.visibility == "observer" and e.payload["memory_ids"] for e in got)


def test_embedding_cache_is_bounded():
    emb = Embedder(None, None, cache_size=3)
    asyncio.run(emb.embed([f"text {i}" for i in range(10)]))
    assert len(emb.cache) == 3
