"""Validate a model answer and apply it to the agent's subjective state (README_AGENT_LIFECYCLE §3-5).

Single writer: only this module changes beliefs, goals, assessments and the plan, and only
from schema-validated model output. Every change emits its event.
"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import ValidationError

from mas.agents.memory import Candidate
from mas.contracts.agent import (
    Belief,
    Goal,
    MemoryRecord,
    MindState,
    ModelResponse,
    ObservationPacket,
    RelationshipAssessment,
)
from mas.contracts.config import TownConfig
from mas.contracts.events.catalogue import AssessmentUpdated, BeliefUpdated, GoalEvent, StateUpdated
from mas.contracts.events.emitted import Emitted, agent_actor, agent_subject
from mas.contracts.ids import SIM_EPOCH_MS, new_id
from mas.contracts.vocabulary import agent_action_name, agent_text, from_agent_action
from mas.models.router import InvalidOutput
from mas.models.schema import extract_json
from mas.rng import make_rng

MAX_RECENT = 10
MAX_INTENTS = 20


def describe_validation_error(exc: ValidationError, limit: int = 4) -> str:
    parts = []
    for err in exc.errors()[:limit]:
        loc = ".".join(str(x) for x in err["loc"]) or "(root)"
        parts.append(f"{loc}: {err['msg']}")
    more = len(exc.errors()) - limit
    return "; ".join(parts) + (f"; and {more} more" if more > 0 else "")


def people_in_view(obs: ObservationPacket) -> set[str]:
    out = {n.agent_id for n in obs.nearby_agents}
    out |= {m.sender for m in obs.inbox}
    out |= {t.sender for t in obs.open_trades}
    return out


class ResponseValidator:
    """Callable used by the router: text in, a checked :class:`ModelResponse` out (or InvalidOutput)."""

    def __init__(
        self,
        agent_id: str,
        model_cls: type[ModelResponse],
        obs: ObservationPacket,
        mind: MindState,
        memories: Sequence[MemoryRecord],
    ) -> None:
        self.agent_id = agent_id
        self.model_cls = model_cls
        self.evidence = obs.evidence_ids() | {m.memory_id for m in memories}
        self.goal_ids = {g.goal_id for g in mind.goals}
        self.people = (set(mind.known_agents) | people_in_view(obs)) - {agent_id}
        self.permitted = [agent_action_name(a) for a in obs.permitted_actions]
        self.internal = {a.value for a in obs.permitted_actions}

    def parse(self, text: str) -> ModelResponse:
        try:
            data = extract_json(text)
        except ValueError as exc:
            raise InvalidOutput(str(exc)) from None
        if not isinstance(data, dict):
            raise InvalidOutput("the answer must be one JSON object")
        decision = data.get("decision")
        action = decision.get("action") if isinstance(decision, dict) else None
        written = action.get("action_type") if isinstance(action, dict) else None
        if isinstance(action, dict):  # agent vocabulary -> internal names (mas.contracts.vocabulary)
            action = decision["action"] = from_agent_action(action)  # type: ignore[index]
        chosen = action.get("action_type") if isinstance(action, dict) else None
        if isinstance(chosen, str) and chosen not in self.internal:
            raise InvalidOutput(
                f"action_type {written!r} is not allowed now; choose one of: {', '.join(self.permitted)}"
            )
        try:
            return self.model_cls.model_validate(data)
        except ValidationError as exc:
            raise InvalidOutput(agent_text(describe_validation_error(exc))) from None

    def check(self, resp: ModelResponse) -> ModelResponse:
        problems = []
        unknown = sorted(resp.cited_evidence() - self.evidence)
        if unknown:
            problems.append(f"evidence_refs not among the ids you were shown: {', '.join(unknown[:5])}")
        for g in resp.goal_updates:
            if g.goal_id is not None and g.goal_id not in self.goal_ids:
                problems.append(f"goal_updates: unknown goal_id {g.goal_id}")
        if resp.plan and resp.plan.goal_id and resp.plan.goal_id not in self.goal_ids:
            problems.append(f"plan: unknown goal_id {resp.plan.goal_id}")
        for a in resp.relationship_assessments:
            if a.agent_id not in self.people:
                problems.append(f"relationship_assessments: you have not met {a.agent_id}")
        if problems:
            raise InvalidOutput("; ".join(problems))
        return resp

    def __call__(self, text: str) -> ModelResponse:
        return self.check(self.parse(text))


class IdGen:
    """Deterministic IDs for runtime-assigned subjective objects (beliefs, goals)."""

    def __init__(self, seed: int, town_id: str, mind: MindState, tick: int) -> None:
        self.seed, self.town_id, self.mind, self.tick = seed, town_id, mind, tick

    def __call__(self, prefix: str) -> str:
        self.mind.id_counter += 1
        rng = make_rng(self.seed, self.town_id, self.mind.agent_id, "mind", self.mind.id_counter)
        return new_id(prefix, rng, SIM_EPOCH_MS + self.tick * 1000)


def _norm(text: str) -> str:
    return " ".join(text.casefold().split())


def observation_candidates(obs: ObservationPacket, mind: MindState) -> list[Candidate]:
    """Automatic memory candidates from what the agent just perceived (README_AGENT_MEMORY §4b)."""
    out = []
    for m in obs.inbox:
        name = mind.known_agents.get(m.sender, m.sender)
        out.append(
            Candidate(
                summary=f"{name} ({m.sender}) said via {m.channel}: {m.text}"[:300],
                type="social",
                importance_hint=0.4,
                entities=[m.sender],
                source=f"told_by:{m.sender}",
                confidence=0.7,
            )
        )
    for o in obs.outcomes:
        if o.result == "accepted":
            continue
        intent = mind.intents.get(o.proposal_id, "an action")
        why = f" ({o.reason.value})" if o.reason else ""
        out.append(
            Candidate(
                summary=f"Tick {obs.tick}: my attempt '{intent}' was {o.result}{why}."[:300],
                type="episodic",
                importance_hint=0.4,
                consequence=0.3,
            )
        )
    return out


def apply_response(
    mind: MindState,
    resp: ModelResponse,
    obs: ObservationPacket,
    tick: int,
    cfg: TownConfig,
    ids: IdGen,
) -> tuple[list[Emitted], list[Candidate]]:
    aid = mind.agent_id
    kw = {"actor": agent_actor(aid), "subject": agent_subject(aid), "visibility": "private"}
    events: list[Emitted] = []
    archived: list[Candidate] = []

    def emit(event_type: str, payload: object) -> None:
        events.append(Emitted(event_type, payload, **kw))  # type: ignore[arg-type]

    # beliefs
    for bu in resp.belief_updates:
        key = _norm(bu.proposition)
        existing = next((b for b in mind.beliefs if _norm(b.proposition) == key), None)
        if bu.op == "retract":
            if existing is not None:
                mind.beliefs.remove(existing)
                emit(
                    "agent.belief_updated",
                    BeliefUpdated(
                        belief_id=existing.belief_id,
                        proposition=existing.proposition,
                        old_confidence=existing.confidence,
                        new_confidence=0.0,
                        evidence_refs=bu.evidence_refs,
                        retracted=True,
                    ),
                )
            continue
        if existing is not None:
            old = existing.confidence
            existing.confidence = bu.confidence
            existing.evidence_refs = sorted(set(existing.evidence_refs) | set(bu.evidence_refs))[-10:]
            existing.updated_tick = tick
            belief = existing
        else:
            old = None
            belief = Belief(
                belief_id=ids("blf"),
                proposition=bu.proposition,
                confidence=bu.confidence,
                evidence_refs=bu.evidence_refs,
                updated_tick=tick,
            )
            mind.beliefs.append(belief)
        emit(
            "agent.belief_updated",
            BeliefUpdated(
                belief_id=belief.belief_id,
                proposition=belief.proposition,
                old_confidence=old,
                new_confidence=belief.confidence,
                evidence_refs=bu.evidence_refs,
            ),
        )
    cap = cfg.lifecycle.beliefs.max_active
    while len(mind.beliefs) > cap:
        drop = min(mind.beliefs, key=lambda b: (b.confidence, b.updated_tick, b.belief_id))
        mind.beliefs.remove(drop)
        archived.append(
            Candidate(summary=f"I used to think: {drop.proposition}", type="semantic", importance_hint=0.3)
        )

    # goals
    for gu in resp.goal_updates:
        if gu.op == "create":
            assert gu.description is not None and gu.priority is not None
            goal = Goal(
                goal_id=ids("goal"), description=gu.description, priority=gu.priority, created_tick=tick
            )
            mind.goals.append(goal)
            emit(
                "agent.goal_created",
                GoalEvent(
                    goal_id=goal.goal_id,
                    description=goal.description,
                    priority=goal.priority,
                    reason=gu.reason,
                ),
            )
            continue
        g = next((x for x in mind.goals if x.goal_id == gu.goal_id), None)
        if g is None:
            continue
        if gu.op == "reprioritise" and gu.priority is not None:
            emit(
                "agent.state_updated",
                StateUpdated(changes={"goal_priority": {g.goal_id: [g.priority, gu.priority]}}),
            )
            g.priority = gu.priority
        elif gu.op in ("complete", "abandon"):
            mind.goals.remove(g)
            emit(
                "agent.goal_completed" if gu.op == "complete" else "agent.goal_abandoned",
                GoalEvent(
                    goal_id=g.goal_id, description=g.description, priority=g.priority, reason=gu.reason
                ),
            )
    gcap = cfg.lifecycle.goals.max_active
    while len(mind.goals) > gcap:
        g = min(mind.goals, key=lambda x: (x.priority, -x.created_tick, x.goal_id))
        mind.goals.remove(g)
        emit(
            "agent.goal_abandoned",
            GoalEvent(
                goal_id=g.goal_id, description=g.description, priority=g.priority, reason="too many goals"
            ),
        )

    # subjective assessments, change per cycle limited (README_RELATIONSHIPS §4)
    step = cfg.relationships.max_change_per_cycle
    for ra in resp.relationship_assessments:
        prev = mind.assessments.get(ra.agent_id)

        def limited(new: float | None, old: float | None) -> float | None:
            if new is None:
                return old
            if old is None:
                return new
            return round(min(max(new, old - step), old + step), 4)

        merged = RelationshipAssessment(
            agent_id=ra.agent_id,
            trust=limited(ra.trust, prev.trust if prev else None),
            liking=limited(ra.liking, prev.liking if prev else None),
            note=ra.note if ra.note is not None else (prev.note if prev else None),
        )
        if merged != prev:
            mind.assessments[ra.agent_id] = merged
            emit(
                "relationship.assessment_updated",
                AssessmentUpdated(
                    agent_id=aid,
                    other_id=ra.agent_id,
                    trust=merged.trust,
                    liking=merged.liking,
                    note=merged.note,
                ),
            )

    # plan (no chain-of-thought: only the steps are kept)
    if resp.plan is not None and resp.plan != mind.plan:
        mind.plan = resp.plan
        emit("agent.state_updated", StateUpdated(changes={"plan": resp.plan.model_dump(mode="json")}))

    return events, archived  # beliefs pushed out by the cap, to keep as memories


def note_seen(mind: MindState, obs: ObservationPacket) -> None:
    for n in obs.nearby_agents:
        mind.known_agents[n.agent_id] = n.name
    for sender in sorted({m.sender for m in obs.inbox} | {t.sender for t in obs.open_trades}):
        mind.known_agents.setdefault(sender, sender)
    mind.known_agents.pop(mind.agent_id, None)


def note_decision(mind: MindState, proposal_id: str, intent: str, tick: int) -> None:
    mind.intents[proposal_id] = intent
    while len(mind.intents) > MAX_INTENTS:
        mind.intents.pop(next(iter(mind.intents)))
    mind.recent.append(f"tick {tick}: {intent}")
    del mind.recent[:-MAX_RECENT]
