"""Rule-based mock agents (README_AGENT_RUNTIME §7).

Same interface as LLM agents: ``decide(observation, rng) -> ModelResponse``. Rules are simple,
driven by traits and needs, and seeded, so a mock run is exactly reproducible. They exist for
development, deterministic tests and as a non-LLM baseline; they are not a model of people.
The rules contain no group outcome: each rule looks only at the agent's own observation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from mas.contracts.actions import ActionRequest, ActionType
from mas.contracts.agent import Decision, ModelResponse, ObservationPacket, Traits
from mas.contracts.config.sections import RecipeDef

A = ActionType
DEFAULT_PRICE = {"food": 3, "wood": 2, "stone": 3, "herbs": 2, "tools": 8, "medicine": 6}
SMALL_TALK = (
    "Good day.",
    "The weather is changing.",
    "I was at the orchard earlier.",
    "Has anyone been to the forest lately?",
    "The market was quiet this morning.",
    "I am heading out to work.",
    "Does anyone have spare wood?",
    "I could use some food.",
)
BOARD_POSTS = (
    "Selling surplus at the market.",
    "Looking for wood and stone.",
    "Who knows where to find herbs?",
)
ROLE_RESOURCES = {
    "specialist.gatherer": ("food", "wood"),
    "specialist.builder": ("wood", "stone"),
    "specialist.caretaker": ("herbs", "food"),
    "specialist.trader": ("food",),
    "specialist.researcher": ("food", "herbs"),
}


@dataclass(frozen=True)
class MockKnowledge:
    """What a mock agent knows at spawn: the public map and its own starting knowledge."""

    agent_id: str
    role: str
    home: str
    nodes: dict[str, tuple[str, str]]  # node_id -> (location, resource)
    recipes: dict[str, RecipeDef]
    location_kinds: dict[str, str]
    markets: tuple[str, ...]
    edible: frozenset[str] = field(default_factory=lambda: frozenset({"food"}))


def _t(value: float | None) -> float:
    return 0.5 if value is None else value


class MockAgent:
    kind = "mock"
    prompt_template_version = "mock-1"

    def __init__(self, knowledge: MockKnowledge, traits: Traits) -> None:
        self.k = knowledge
        self.traits = traits

    # ------------------------------------------------------------------ interface
    def decide(self, obs: ObservationPacket, rng: np.random.Generator) -> ModelResponse:
        permitted = set(obs.permitted_actions)
        for rule in self._rules():
            choice = rule(obs, rng)
            if choice is None:
                continue
            action_type, params, why = choice
            if action_type not in permitted:
                continue
            req = ActionRequest(action_type=action_type, parameters=params, intent_summary=why)
            return ModelResponse(decision=Decision(type="act", action=req, intent_summary=why))
        return ModelResponse(decision=Decision(type="wait", intent_summary="nothing urgent to do"))

    # ------------------------------------------------------------------ helpers
    def _rules(self) -> list[Any]:
        return [
            self._answer_trade,
            self._medicine,
            self._eat,
            self._rest,
            self._find_food,
            self._talk,
            self._propose_trade,
            self._give,
            self._sell,
            self._craft,
            self._build,
            self._learn,
            self._commit,
            self._gather,
        ]

    def _move(
        self, obs: ObservationPacket, to: str, why: str
    ) -> tuple[ActionType, dict[str, Any], str] | None:
        if to == obs.self_view.location:
            return None
        return A.MOVE, {"to": to}, why

    def _surplus(self, inv: dict[str, int], at_least: int) -> list[str]:
        return sorted(
            (r for r, q in inv.items() if r != "coins" and q >= at_least), key=lambda r: (-inv[r], r)
        )

    def _price(self, obs: ObservationPacket, resource: str, side: str, rng: np.random.Generator) -> int:
        quote = next((q for q in obs.market_quotes if q.resource == resource), None)
        ref = None
        if quote is not None:
            ref = (quote.best_ask if side == "buy" else quote.best_bid) or quote.last_price
        base = ref or DEFAULT_PRICE.get(resource, 3)
        risk = _t(self.traits.risk_tolerance)
        shift = int(rng.integers(0, 2)) if side == "buy" else -int(rng.integers(0, 2))
        if risk > 0.6:
            shift = -shift  # bolder agents bargain harder
        return max(1, base + shift)

    # ------------------------------------------------------------------ rules
    def _answer_trade(self, obs: ObservationPacket, rng: np.random.Generator) -> Any:
        inv = obs.self_view.inventory
        agree = _t(self.traits.agreeableness)
        for t in obs.open_trades:
            can = all(inv.get(r, 0) >= q for r, q in t.request.items())
            fair = sum(t.offer.values()) >= sum(t.request.values()) * (1.3 - 0.6 * agree)
            if can and fair:
                return A.TRADE_ACCEPT, {"tx_id": t.tx_id}, "the exchange suits me"
            if rng.random() < 0.5:
                return A.TRADE_REJECT, {"tx_id": t.tx_id}, "not interested in this exchange"
        return None

    def _medicine(self, obs: ObservationPacket, rng: np.random.Generator) -> Any:
        if obs.self_view.health < 0.6 and obs.self_view.inventory.get("medicine", 0) > 0:
            return A.EAT, {"resource": "medicine", "qty": 1}, "I feel unwell"
        return None

    def _eat(self, obs: ObservationPacket, rng: np.random.Generator) -> Any:
        hunger = obs.self_view.needs.get("food", 0.0)
        food = obs.self_view.inventory.get("food", 0)
        if hunger >= 0.4 and food > 0:
            return A.EAT, {"resource": "food", "qty": min(food, 3 if hunger >= 0.75 else 2)}, "I am hungry"
        return None

    def _rest(self, obs: ObservationPacket, rng: np.random.Generator) -> Any:
        if obs.self_view.energy < 0.25:
            return A.REST, {"ticks": 6}, "I am tired"
        return None

    def _find_food(self, obs: ObservationPacket, rng: np.random.Generator) -> Any:
        sv = obs.self_view
        if sv.needs.get("food", 0.0) < 0.5 or sv.inventory.get("food", 0) > 0:
            return None
        coins = sv.inventory.get("coins", 0)
        if coins >= 3 and self.k.markets and rng.random() < 0.5:
            market = self.k.markets[0]
            if sv.location == market:
                price = min(coins, self._price(obs, "food", "buy", rng))
                return (
                    A.MARKET_ORDER,
                    {"side": "buy", "resource": "food", "qty": 1, "price": price},
                    "buying food",
                )
            return self._move(obs, market, "going to buy food")
        return self._go_gather(obs, "food", rng)

    def _talk(self, obs: ObservationPacket, rng: np.random.Generator) -> Any:
        extra = _t(self.traits.extraversion)
        if rng.random() >= 0.05 + 0.15 * extra:
            return None
        if obs.nearby_agents:
            text = SMALL_TALK[int(rng.integers(len(SMALL_TALK)))]
            if rng.random() < 0.5:
                other = obs.nearby_agents[int(rng.integers(len(obs.nearby_agents)))]
                return (
                    A.COMMUNICATION_SEND,
                    {"channel": "direct", "recipients": [other.agent_id], "text": text},
                    "chatting",
                )
            return A.COMMUNICATION_SEND, {"channel": "local", "text": text}, "chatting"
        if self.k.location_kinds.get(obs.self_view.location) == "public" and rng.random() < 0.3:
            text = BOARD_POSTS[int(rng.integers(len(BOARD_POSTS)))]
            return A.COMMUNICATION_SEND, {"channel": "town_board", "text": text}, "posting a notice"
        return None

    def _propose_trade(self, obs: ObservationPacket, rng: np.random.Generator) -> Any:
        if not obs.nearby_agents or rng.random() >= 0.05 + 0.15 * _t(self.traits.risk_tolerance):
            return None
        inv = obs.self_view.inventory
        surplus = self._surplus(inv, 4)
        if not surplus:
            return None
        give = surplus[0]
        want = "food" if give != "food" else ("wood" if rng.random() < 0.5 else "coins")
        other = obs.nearby_agents[int(rng.integers(len(obs.nearby_agents)))]
        offer = {give: 2}
        request = {want: 1 + int(rng.integers(2))}
        return (
            A.TRADE_PROPOSE,
            {"to": other.agent_id, "offer": offer, "request": request, "expires_in": 6},
            "offering an exchange",
        )

    def _give(self, obs: ObservationPacket, rng: np.random.Generator) -> Any:
        if not obs.nearby_agents or obs.self_view.inventory.get("food", 0) < 4:
            return None
        if rng.random() >= 0.04 * _t(self.traits.agreeableness):
            return None
        other = obs.nearby_agents[int(rng.integers(len(obs.nearby_agents)))]
        return A.GIVE, {"to": other.agent_id, "items": {"food": 1}}, "sharing some food"

    def _sell(self, obs: ObservationPacket, rng: np.random.Generator) -> Any:
        if not self.k.markets:
            return None
        inv = obs.self_view.inventory
        surplus = [r for r in self._surplus(inv, 6) if not (r == "food" and inv[r] < 8)]
        trader = self.k.role == "specialist.trader"
        if not surplus or rng.random() >= (0.6 if trader else 0.25):
            return None
        market = self.k.markets[0]
        if obs.self_view.location != market:
            return self._move(obs, market, "taking goods to the market")
        res = surplus[0]
        return (
            A.MARKET_ORDER,
            {"side": "sell", "resource": res, "qty": 3, "price": self._price(obs, res, "sell", rng)},
            f"selling {res}",
        )

    def _craft(self, obs: ObservationPacket, rng: np.random.Generator) -> Any:
        inv = obs.self_view.inventory
        for rid in sorted(self.k.recipes):
            r = self.k.recipes[rid]
            if not all(inv.get(res, 0) >= q for res, q in r.inputs.items()):
                continue
            if rng.random() >= 0.5:
                continue
            if r.requires.structure:
                place = next(
                    (loc for loc, kind in sorted(self.k.location_kinds.items()) if kind == "workshop_area"),
                    None,
                )
                if place and obs.self_view.location != place:
                    return self._move(obs, place, f"going to make {rid}")
            return A.CRAFT, {"recipe_id": rid, "qty": 1}, f"making {rid}"
        return None

    def _build(self, obs: ObservationPacket, rng: np.random.Generator) -> Any:
        inv = obs.self_view.inventory
        builder = self.k.role == "specialist.builder"
        if rng.random() >= (0.5 if builder else 0.1):
            return None
        loc = obs.self_view.location
        wood, stone, tools = inv.get("wood", 0), inv.get("stone", 0), inv.get("tools", 0)
        if builder and wood >= 8 and stone >= 4 and rng.random() < 0.3:
            workshop = next(
                (x for x, k in sorted(self.k.location_kinds.items()) if k == "workshop_area"), None
            )
            if workshop and loc != workshop:
                return self._move(obs, workshop, "going to build a workshop")
            if workshop:
                stype = "oven" if tools and "bread" in self.k.recipes and rng.random() < 0.5 else "workshop"
                return A.BUILD, {"structure_type": stype, "location": loc}, f"building a {stype}"
        if tools >= 1 and wood >= 10 and stone >= 5:
            if loc != self.k.home:
                return self._move(obs, self.k.home, "going home to build")
            return A.BUILD, {"structure_type": "house", "location": loc}, "building a house"
        return None

    def _learn(self, obs: ObservationPacket, rng: np.random.Generator) -> Any:
        if self.k.role == "specialist.researcher" and rng.random() < 0.15:
            return A.RESEARCH, {"topic": "better ways to work"}, "studying"
        if rng.random() < 0.03 * _t(self.traits.openness):
            return A.EXPLORE, {}, "looking around"
        return None

    def _commit(self, obs: ObservationPacket, rng: np.random.Generator) -> Any:
        if not obs.nearby_agents or rng.random() >= 0.01:
            return None
        other = obs.nearby_agents[int(rng.integers(len(obs.nearby_agents)))]
        return (
            A.COMMITMENT_MAKE,
            {
                "to": other.agent_id,
                "description": "I will bring you some wood",
                "due_tick": obs.tick + 24,
                "terms": {"wood": 1},
            },
            "promising help",
        )

    def _go_gather(self, obs: ObservationPacket, resource: str, rng: np.random.Generator) -> Any:
        here = {v.node_id: v for v in obs.visible_resources}
        options = sorted(n for n, (_, r) in self.k.nodes.items() if r == resource)
        if not options:
            return None
        for nid in options:
            seen = here.get(nid)
            if seen is not None and seen.level != "empty":
                return A.GATHER, {"node_id": nid, "resource": resource, "qty": 3}, f"gathering {resource}"
        away = [n for n in options if n not in here]
        if not away:
            return None
        target = away[int(rng.integers(len(away)))]
        return self._move(obs, self.k.nodes[target][0], f"heading out for {resource}")

    def _gather(self, obs: ObservationPacket, rng: np.random.Generator) -> Any:
        inv = obs.self_view.inventory
        known = sorted({r for _, r in self.k.nodes.values()})
        if not known:
            return None
        if inv.get("food", 0) < 6 and "food" in known:
            wanted = ["food"]
        else:
            wanted = [r for r in ROLE_RESOURCES.get(self.k.role, ()) if r in known] or known
        resource = wanted[int(rng.integers(len(wanted)))]
        return self._go_gather(obs, resource, rng)
