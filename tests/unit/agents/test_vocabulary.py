"""Agents see neutral names for group and proposal mechanics (mas/contracts/vocabulary.py)."""

from __future__ import annotations

import json

import pytest

from mas.agents import prompts
from mas.agents.mind import ResponseValidator
from mas.contracts import vocabulary
from mas.contracts.actions import ActionType
from mas.contracts.agent import KnowledgeView, MindState, Traits, response_model_for
from mas.models.router import InvalidOutput
from tests.helpers import A1, A2, act, make_engine
from tests.unit.agents.test_prompts import OUTCOME_WORDS


def _engine_with_group():
    e = make_engine()
    act(
        e,
        A1,
        "institution.propose",
        name="River",
        kind="association",
        purpose="trade",
        charter={
            "decision_rule": "consensus",
            "offices": [{"office_id": "keeper", "permissions": ["dissolve"]}],
        },
        invitees=[A2],
    )
    iid = next(iter(e.state.institutions))
    act(e, A2, "institution.join", institution_id=iid)
    act(e, A1, "institution.found", institution_id=iid)
    act(
        e,
        A1,
        "governance.propose",
        scope={"kind": "institution", "id": iid},
        kind="assign_office",
        text="Ana keeps the store",
        effect={"office_id": "keeper", "candidate_id": A1},
    )
    return e, iid


def test_every_action_has_one_internal_and_one_agent_name():
    for a in ActionType:
        assert vocabulary.internal_action_name(vocabulary.agent_action_name(a)) == a.value
    assert not OUTCOME_WORDS.search(" ".join(vocabulary.agent_action_name(a) for a in ActionType))


def test_prompt_with_groups_and_proposals_has_no_outcome_words():
    e, _ = _engine_with_group()
    obs = e.observe(A2)
    assert obs.groups and obs.open_proposals
    know = KnowledgeView(display_name="Bo", town_name="Ashford", role="specialist.gatherer")
    mind = MindState(agent_id=A2)
    text = prompts.system_prompt(know, Traits(), mind, obs.permitted_actions)
    text += prompts.decide_user_prompt(know, [], mind, obs)
    schema = vocabulary.agent_schema(response_model_for(obs.permitted_actions).model_json_schema())
    found = sorted({m.group(0).lower() for m in OUTCOME_WORDS.finditer(text + json.dumps(schema))})
    assert not found, found
    assert "proposal.vote" in text and "no_objection" in text and "group_id" in text


def test_validator_maps_agent_names_back_and_rejects_others():
    e, iid = _engine_with_group()
    obs = e.observe(A2)
    pid = obs.open_proposals[0].proposal_id
    v = ResponseValidator(A2, response_model_for(obs.permitted_actions), obs, MindState(agent_id=A2), [])
    answer = {
        "decision": {
            "type": "act",
            "intent_summary": "vote",
            "action": {"action_type": "proposal.vote", "parameters": {"proposal_id": pid, "choice": "yes"}},
        }
    }
    resp = v(json.dumps(answer))
    assert resp.decision.action is not None and resp.decision.action.action_type == ActionType.GOVERNANCE_VOTE
    answer["decision"]["action"] = {"action_type": "group.leave", "parameters": {"group_id": iid}}
    resp = v(json.dumps(answer))
    assert resp.decision.action.parameters == {"institution_id": iid}
    answer["decision"]["action"] = {"action_type": "group.spend", "parameters": {}}
    with pytest.raises(InvalidOutput) as err:
        v(json.dumps(answer))
    assert "group.spend" in str(err.value) and "institution" not in str(err.value)


def test_agent_parameters_are_translated_to_internal_values():
    action = {
        "action_type": "proposal.make",
        "parameters": {
            "scope": {"kind": "group", "id": "inst-town-a-01JF3ZQ8K7N2FW9P3GXAQ4HYBR"},
            "kind": "amend_charter",
            "text": "x",
            "effect": {"charter": {"decision_rule": "no_objection"}},
        },
    }
    out = vocabulary.from_agent_action(action)
    assert out["action_type"] == "governance.propose"
    assert out["parameters"]["scope"]["kind"] == "institution"
    assert out["parameters"]["effect"]["charter"]["decision_rule"] == "consensus"
