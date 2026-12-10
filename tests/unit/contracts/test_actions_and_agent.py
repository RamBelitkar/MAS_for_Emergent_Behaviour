from __future__ import annotations

import pytest
from pydantic import ValidationError

from mas.contracts.actions import (
    ACTION_PARAMETERS,
    ActionProposal,
    ActionRequest,
    ActionType,
    Outcome,
    RejectionReason,
)
from mas.contracts.agent import GoalUpdate, MemoryRecord, ModelResponse, response_model_for
from mas.contracts.ids import new_id


def test_every_action_has_a_parameter_model():
    assert set(ACTION_PARAMETERS) == set(ActionType)


def test_action_request_validates_parameters():
    ActionRequest(action_type=ActionType.GATHER, parameters={"node_id": "node-orchard-1", "resource": "food"})
    with pytest.raises(ValidationError):
        ActionRequest(action_type=ActionType.GATHER, parameters={"node_id": "orchard", "resource": "food"})
    with pytest.raises(ValidationError):
        ActionRequest(action_type=ActionType.WAIT, parameters={"anything": 1})


def test_communication_needs_recipients_on_direct_channel():
    with pytest.raises(ValidationError):
        ActionRequest(action_type="communication.send", parameters={"channel": "direct", "text": "hi"})
    ActionRequest(action_type="communication.send", parameters={"channel": "town_board", "text": "hi"})


def test_proposal_tick_order():
    base = dict(proposal_id=new_id("prop"), agent_id="agent-town-a-001", action_type="wait")
    ActionProposal(**base, decision_started_tick=3, submitted_tick=5)
    with pytest.raises(ValidationError):
        ActionProposal(**base, decision_started_tick=5, submitted_tick=3)


def test_outcome_reason_only_when_rejected():
    pid = new_id("prop")
    Outcome(proposal_id=pid, result="rejected", reason=RejectionReason.NODE_DEPLETED, applied_tick=1)
    with pytest.raises(ValidationError):
        Outcome(proposal_id=pid, result="rejected", applied_tick=1)
    with pytest.raises(ValidationError):
        Outcome(proposal_id=pid, result="accepted", reason=RejectionReason.EXPIRED, applied_tick=1)


def _response(action_type="move", params=None, decision_type="act"):
    action = {"action_type": action_type, "parameters": params or {"to": "loc-market"}}
    decision = {"type": decision_type, "intent_summary": "go"}
    if decision_type == "act":
        decision["action"] = action
    return {"decision": decision}


def test_model_response_act_and_wait():
    ModelResponse.model_validate(_response())
    ModelResponse.model_validate(_response(decision_type="wait"))
    with pytest.raises(ValidationError):
        ModelResponse.model_validate({"decision": {"type": "act", "intent_summary": "x"}})


def test_restricted_response_model_only_allows_permitted_actions():
    model = response_model_for([ActionType.MOVE, ActionType.WAIT])
    model.model_validate(_response())
    with pytest.raises(ValidationError):
        model.model_validate(_response("gather", {"node_id": "node-a", "resource": "food"}))
    enum = model.model_json_schema()["$defs"]["RestrictedActionRequest"]["properties"]["action_type"]["enum"]
    assert enum == ["move", "wait"]


def test_goal_update_rules():
    GoalUpdate(op="create", description="eat", priority=0.5)
    with pytest.raises(ValidationError):
        GoalUpdate(op="create", description="eat")
    with pytest.raises(ValidationError):
        GoalUpdate(op="abandon")


def test_chain_of_thought_cannot_be_smuggled_in():
    data = _response()
    data["reasoning"] = "long hidden thoughts"
    with pytest.raises(ValidationError):
        ModelResponse.model_validate(data)
    data = _response()
    data["decision"]["intent_summary"] = "x" * 201
    with pytest.raises(ValidationError):
        ModelResponse.model_validate(data)


def test_reflection_memory_must_cite_sources():
    base = dict(
        memory_id=new_id("mem"),
        agent_id="agent-town-a-001",
        tick=5,
        summary="s",
        importance=0.5,
        confidence=0.5,
        source="reflection",
        last_accessed_tick=5,
    )
    with pytest.raises(ValidationError):
        MemoryRecord(type="reflection", **base)
    MemoryRecord(type="reflection", derived_from=[new_id("mem")], **base)
    with pytest.raises(ValidationError):
        MemoryRecord(type="episodic", **{**base, "source": "told_by:someone"})
