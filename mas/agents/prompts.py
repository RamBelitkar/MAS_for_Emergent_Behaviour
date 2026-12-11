"""Prompt templates for LLM agents (README_AGENT_LIFECYCLE §3-4, §8).

Every template has a version string recorded in the events it produces
(``agent.decision_proposed.prompt_template_version``); change the text ⇒ bump the version.

Rules for every template (README_DEVELOPMENT_GUIDE §8, AGENTS.md §4):
- the world is described as mechanics, never as a goal for the group;
- no group-outcome words (checked by ``tests/unit/agents/test_prompts.py``);
- the model is asked for structured fields only, never for its reasoning.

Structured data goes between ``<knowledge>``, ``<memories>`` and ``<observation>`` tags as
compact JSON or short lines, so the model, and the mock provider, can find it.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from mas.agents.personality import PERSONALITY_VERSION, render_traits
from mas.contracts.actions import ActionType
from mas.contracts.agent import KnowledgeView, MemoryRecord, MindState, ObservationPacket, Traits
from mas.contracts.vocabulary import agent_action_name, to_agent

DECIDE_VERSION = f"decide-3+{PERSONALITY_VERSION}"
REFLECT_VERSION = "reflect-1"
SUBAGENTS_VERSION = f"subagents-3+{PERSONALITY_VERSION}"

A = ActionType
ACTION_HELP: dict[ActionType, str] = {
    A.MOVE: '{"to": place id} - travel to another place (takes several ticks)',
    A.GATHER: '{"node_id", "resource", "qty"} - collect from a resource spot at your place',
    A.CRAFT: '{"recipe_id", "qty"} - make items from a recipe you know',
    A.BUILD: '{"structure_type", "location"} - build a structure at your place',
    A.REPAIR: '{"structure_id"} - repair a structure',
    A.EAT: '{"resource", "qty"} - eat something you carry',
    A.REST: '{"ticks"} - rest for a number of ticks',
    A.GIVE: '{"to": person id, "items": {resource: qty}} - hand items to someone at your place',
    A.TRADE_PROPOSE: '{"to": person id, "offer": {resource: qty}, "request": {resource: qty}, "expires_in"}'
    " - offer an exchange to one person",
    A.TRADE_ACCEPT: '{"tx_id"} - accept an exchange offered to you',
    A.TRADE_REJECT: '{"tx_id"} - decline an exchange offered to you',
    A.TRADE_CANCEL: '{"tx_id"} - withdraw an exchange you offered',
    A.MARKET_ORDER: '{"side": "buy" or "sell", "resource", "qty", "price"} - order at the market you are at'
    " (price in coins per unit)",
    A.MARKET_CANCEL: '{"order_id"} - cancel one of your market orders',
    A.COMMUNICATION_SEND: '{"channel": "direct" | "local" | "group" | "town_board" | "cross_town_direct" |'
    ' "cross_town_board", "recipients": [ids], "text", "reply_to"} - say something (direct needs person'
    " ids, group needs group ids you belong to; cross_town_direct reaches people in another town by id,"
    " cross_town_board posts on other towns' boards, recipients = town ids or none for every open road)",
    A.COMMITMENT_MAKE: '{"to": person id, "description", "due_tick", "terms"} - make a recorded promise',
    A.COMMITMENT_FULFIL: '{"commitment_id"} - mark a promise you made as kept',
    A.EXPLORE: '{"area": place id} - look around a place for resource spots',
    A.RESEARCH: '{"topic"} - try to work out a new recipe',
    A.STEAL: '{"target": person id, "resource", "qty"} - take something from someone at your place',
    A.WAIT: "{} - do nothing this turn",
    A.MIGRATE_REQUEST: '{"town_id": town id} - leave this town for good and move to another one, taking'
    " what you carry",
    # groups: names, kinds, purposes and charters are entirely up to the people who start them
    A.INSTITUTION_PROPOSE: '{"name", "kind", "purpose", "scope": "members" | "town", "charter":'
    ' {"membership": "open" | "invite" | "vote", "decision_rule": "founder" | "majority" |'
    ' "supermajority" | "no_objection" | "office_holder", "offices": [{"office_id", "permissions":'
    ' [...], "term_ticks"}], "dues": {resource: qty}, "dues_period_ticks"}, "invitees": [person ids]}'
    " - start forming a group with a shared store",
    A.INSTITUTION_FOUND: '{"group_id": group id} - make a forming group you started official (needs'
    " enough founders)",
    A.INSTITUTION_JOIN: '{"group_id": group id} - join a group, or accept an invitation to found one',
    A.INSTITUTION_LEAVE: '{"group_id": group id} - leave a group',
    A.INSTITUTION_INVITE: '{"group_id", "agent_id": person id} - invite someone to a group',
    A.INSTITUTION_EXPEL: '{"group_id", "agent_id": person id} - remove a member (if you have that right)',
    A.INSTITUTION_CONTRIBUTE: '{"group_id", "items": {resource: qty}} - put items into a group\'s store',
    A.INSTITUTION_SPEND: '{"group_id", "to": person or group id, "items", "reason"} - give out items'
    " from a group's store (if you have that right)",
    A.INSTITUTION_AMEND: '{"group_id", "charter"} - change a group\'s charter (if you have that right)',
    A.INSTITUTION_DISSOLVE: '{"group_id"} - close a group; its store is shared out to members',
    A.GOVERNANCE_PROPOSE: '{"scope": {"kind": "group" | "town", "id": group id or town id}, "kind": "rule" |'
    ' "repeal_rule" | "amend_charter" | "assign_office" | "remove_office_holder" | "spend" | "dissolve" |'
    ' "admit_member" | "expel_member", "text", "effect": {...}, "voting": {"quorum", "closes_in", "ballot":'
    ' "open" | "secret"}} - put a decision to a group\'s vote. effect fields: "rule": {"applies_to":'
    ' {"action_type", "location", "resource"}, "effect": {"kind": "forbid" | "fee" | "tax" | "require" |'
    ' "limit" | "reward", "resource", "amount", "percent", "period_ticks"}}; "repeal_rule_id"; "charter";'
    ' "office_id", "candidate_id"; "spend": {resource: qty}, "spend_to"; "member_id"',
    A.GOVERNANCE_VOTE: '{"proposal_id", "choice": "yes" | "no" | "abstain"} - vote on an open proposal',
}

RESPONSE_GUIDE = """Answer with one JSON object with these fields:
- "belief_updates": list of {"op": "upsert" or "retract", "proposition", "confidence": 0-1,
  "evidence_refs": ids of messages, results, offers, rules or memories shown to you}
- "goal_updates": list of {"op": "create" | "reprioritise" | "complete" | "abandon",
  "goal_id" (not for create), "description", "priority": 0-1, "reason"}
- "relationship_assessments": list of {"agent_id", "trust": 0-1, "liking": 0-1, "note"}
- "plan": {"goal_id", "steps": 1-5 short steps} or null
- "decision": {"type": "act", "action": {"action_type", "parameters", "intent_summary"},
  "intent_summary"} or {"type": "wait", "intent_summary"}
- "memory_candidates": up to 5 {"summary", "type": "episodic" | "semantic" | "social", "importance_hint": 0-1}
Lists may be empty. Only use ids that appear in what you were shown. Keep every text short.
Give only the JSON object, no other text."""


def role_text(role_id: str) -> str:
    kind, _, name = role_id.partition(".")
    name = (name or kind).replace("_", " ")
    return f"{name} (no fixed occupation)" if name == "generalist" else name


def _compact(obj: object) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=False)


def action_help(permitted: Sequence[ActionType]) -> str:
    return "\n".join(f"- {agent_action_name(a)} {ACTION_HELP.get(a, '{...}')}" for a in permitted)


def system_prompt(
    knowledge: KnowledgeView,
    traits: Traits,
    mind: MindState,
    permitted: Sequence[ActionType],
    guide: str = RESPONSE_GUIDE,
) -> str:
    persona = ""
    if mind.persona.values:
        persona += "\nThings you care about: " + ", ".join(mind.persona.values) + "."
    if mind.persona.ambition:
        persona += f"\nA personal aim of yours: {mind.persona.ambition}."
    return f"""You are {knowledge.display_name}, who lives in the town of {knowledge.town_name}.
Your occupation: {role_text(knowledge.role)}.
You make your own choices. Each turn you see what you perceive and remember right now,
and you choose one thing to do.

Your personality:
{render_traits(traits)}{persona}

How the world works:
- Time passes in ticks; a day has {knowledge.ticks_per_day} ticks.
- Needs go from 0 (satisfied) to 1 (pressing). Food need rises over time and falls when you eat.
  Rest need rises while you are active and falls when you rest. Health suffers if needs stay high.
- You can act only where you are. Travel between places takes ticks.
- The world checks every action. An impossible action fails, and next turn you see why.
- Other people decide for themselves. What they say may or may not be true.

Actions you may choose from (parameters in braces):
{action_help(permitted)}

{guide}"""


def _memory_line(m: MemoryRecord, mind: MindState) -> str:
    src = m.source
    if src.startswith("told_by:"):
        who = src.removeprefix("told_by:")
        src = f"told by {mind.known_agents.get(who, who)}"
    elif src == "own_experience":
        src = "own experience"
    return f"- [{m.memory_id}] tick {m.tick}, {src}: {m.summary}"


def context_block(
    knowledge: KnowledgeView, memories: Sequence[MemoryRecord], mind: MindState, obs: ObservationPacket
) -> str:
    places = [{"id": p.location_id, "kind": p.kind, "routes": p.routes} for p in knowledge.places]
    know = {
        "home": knowledge.home,
        "places": places,
        "known_resource_spots": [n.model_dump() for n in knowledge.known_nodes],
        "known_recipes": [r.model_dump(exclude_none=True) for r in knowledge.known_recipes],
        "structures": [s.model_dump() for s in knowledge.structures],
        "edible": knowledge.edible,
    }
    parts = [f"<knowledge>{_compact(know)}</knowledge>"]
    mem_lines = "\n".join(_memory_line(m, mind) for m in memories) or "(none yet)"
    parts.append(f"<memories>\n{mem_lines}\n</memories>")
    beliefs = "\n".join(
        f"- [{b.belief_id}] {b.proposition} (confidence {b.confidence:.2f})" for b in mind.beliefs
    )
    parts.append("Your beliefs:\n" + (beliefs or "- none"))
    if mind.goals:
        goals = "\n".join(
            f"- [{g.goal_id}] {g.description} (priority {g.priority:.2f})"
            for g in sorted(mind.goals, key=lambda g: -g.priority)
        )
        parts.append("Active goals:\n" + goals)
    else:
        parts.append("Active goals: none")
    if mind.plan:
        parts.append("Current plan: " + "; ".join(mind.plan.steps))
    else:
        parts.append("Current plan: none")
    people = []
    for aid, name in sorted(mind.known_agents.items()):
        a = mind.assessments.get(aid)
        view = ""
        if a is not None:
            bits = [
                f"trust {a.trust:.2f}" if a.trust is not None else "",
                f"liking {a.liking:.2f}" if a.liking is not None else "",
            ]
            view = ", ".join(b for b in bits if b) + (f', "{a.note}"' if a.note else "")
        people.append(f"- {aid} {name}" + (f": {view}" if view else ""))
    parts.append("People you have met:\n" + ("\n".join(people[-12:]) or "- nobody yet"))
    if mind.recent:
        parts.append("What you did recently:\n" + "\n".join(f"- {r}" for r in mind.recent[-5:]))
    obs_json = to_agent(obs.model_dump(mode="json", by_alias=True, exclude_defaults=True))
    obs_json["permitted_actions"] = [agent_action_name(a) for a in obs.permitted_actions]
    parts.append(f"<observation>{_compact(obs_json)}</observation>")
    return "\n\n".join(parts)


def decide_user_prompt(
    knowledge: KnowledgeView, memories: Sequence[MemoryRecord], mind: MindState, obs: ObservationPacket
) -> str:
    return context_block(knowledge, memories, mind, obs) + "\n\nIt is your turn. Reply with the JSON object."


REFLECT_SYSTEM = """You are {name}. You look back over some of your memories and write up to {n} short
general lessons you draw from them, each citing the ids of the memories it comes from.
Answer with one JSON object: {{"reflections": [{{"insight": "...", "derived_from": ["mem-..."]}}]}}.
Give only the JSON object, no other text."""


def reflect_prompts(name: str, memories: Sequence[MemoryRecord], mind: MindState, n: int) -> tuple[str, str]:
    lines = "\n".join(_memory_line(m, mind) for m in memories)
    return REFLECT_SYSTEM.format(name=name, n=n), f"<memories>\n{lines}\n</memories>"
