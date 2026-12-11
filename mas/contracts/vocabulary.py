"""Agent-facing names for actions and values (README_GOVERNANCE §4a, AGENTS.md §4).

Internally the actions for organisations and collective decisions are called
``institution.*`` and ``governance.*``, and one voting method is ``consensus``. Those words name
group-level outcomes the project observes, so they never reach an agent. Agents see neutral
names for the same mechanics: ``group.*``, ``proposal.*`` and ``no_objection``.

The mapping is pure data, shared by the world (which writes rule descriptions agents read) and
the agent layer (prompts, response parsing). Internal names stay the only names in events,
storage and docs.
"""

from __future__ import annotations

from typing import Any

from mas.contracts.actions import ActionType

A = ActionType

ACTION_TO_AGENT: dict[ActionType, str] = {
    A.INSTITUTION_PROPOSE: "group.propose",
    A.INSTITUTION_FOUND: "group.found",
    A.INSTITUTION_JOIN: "group.join",
    A.INSTITUTION_LEAVE: "group.leave",
    A.INSTITUTION_INVITE: "group.invite",
    A.INSTITUTION_EXPEL: "group.expel",
    A.INSTITUTION_CONTRIBUTE: "group.contribute",
    A.INSTITUTION_SPEND: "group.spend",
    A.INSTITUTION_AMEND: "group.amend",
    A.INSTITUTION_DISSOLVE: "group.dissolve",
    A.GOVERNANCE_PROPOSE: "proposal.make",
    A.GOVERNANCE_VOTE: "proposal.vote",
}
AGENT_TO_ACTION: dict[str, ActionType] = {v: k for k, v in ACTION_TO_AGENT.items()}

# Values of these keys are translated wherever they occur in parameters or views.
VALUE_KEYS = ("decision_rule", "method", "kind", "scope", "allowed_rules")
VALUE_TO_AGENT = {"consensus": "no_objection", "institution": "group"}
KEY_TO_AGENT = {"institution_id": "group_id"}
AGENT_TO_KEY = {v: k for k, v in KEY_TO_AGENT.items()}
AGENT_TO_VALUE = {v: k for k, v in VALUE_TO_AGENT.items()}


def agent_action_name(action: ActionType) -> str:
    return ACTION_TO_AGENT.get(action, action.value)


def internal_action_name(name: str) -> str:
    """Agent-facing or internal name -> internal name (unknown names pass through)."""
    action = AGENT_TO_ACTION.get(name)
    return action.value if action is not None else name


def _translate(
    obj: Any, table: dict[str, str], key: str | None = None, keys: dict[str, str] | None = None
) -> Any:
    if isinstance(obj, dict):
        keys = keys or {}
        return {keys.get(k, k): _translate(v, table, k, keys) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_translate(v, table, key, keys) for v in obj]
    if isinstance(obj, str) and key in VALUE_KEYS:
        return table.get(obj, obj)
    return obj


def to_agent(obj: Any) -> Any:
    """Translate a JSON-like view (observation, rule) into agent vocabulary."""
    out = _translate(obj, VALUE_TO_AGENT, keys=KEY_TO_AGENT)
    if isinstance(out, dict) and isinstance(out.get("action_type"), str):
        out["action_type"] = ACTION_TO_AGENT.get(ActionType(out["action_type"]), out["action_type"])
    return out


def from_agent_action(action: dict[str, Any]) -> dict[str, Any]:
    """Translate an action as an agent wrote it (``{"action_type", "parameters", ...}``) back."""
    out = dict(action)
    if isinstance(out.get("action_type"), str):
        out["action_type"] = internal_action_name(out["action_type"])
    if isinstance(out.get("parameters"), dict):
        out["parameters"] = _translate(out["parameters"], AGENT_TO_VALUE, keys=AGENT_TO_KEY)
    return out


def agent_text(text: str) -> str:
    """Replace internal action names inside a text written by the world (e.g. a rule summary)."""
    for action, name in ACTION_TO_AGENT.items():
        text = text.replace(action.value, name)
    for internal, name in (*KEY_TO_AGENT.items(), *VALUE_TO_AGENT.items()):
        text = text.replace(internal, name)
    return text


def agent_schema(schema: Any) -> Any:
    """A JSON schema as the model sees it: internal action names and values in enums translated."""
    if isinstance(schema, dict):
        out = {k: agent_schema(v) for k, v in schema.items()}
        for key in ("enum", "const"):
            if key in out:
                out[key] = _enum_value(out[key])
        return out
    if isinstance(schema, list):
        return [agent_schema(v) for v in schema]
    return schema


def _enum_value(v: Any) -> Any:
    if isinstance(v, list):
        return [_enum_value(x) for x in v]
    if isinstance(v, str):
        if v in {a.value for a in ACTION_TO_AGENT}:
            return ACTION_TO_AGENT[ActionType(v)]
        return VALUE_TO_AGENT.get(v, v)
    return v
