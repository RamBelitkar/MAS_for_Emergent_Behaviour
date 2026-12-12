"""Derived state of the whole society, rebuilt from events only (README_OBSERVER_SYSTEM §7).

Objective holdings, health and membership come from ``town.state_sampled``; interactions
(messages, trades, gifts, thefts, commitments, votes), decisions and production come from the
ordinary event stream. The monitor reads this; nothing here touches a town.
"""

from __future__ import annotations

import re
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any, NamedTuple

WINDOW_KEEP = 2000  # ticks of interaction history kept in memory

PROMISE = re.compile(
    r"\b(i promise|i will (repay|pay|return|give|deliver)|you can trust me|i won'?t steal|deal\b)", re.I
)


@dataclass
class Interaction:
    tick: int
    kind: str  # message | trade | gift | theft | theft_failed | trade_rejected | sanction | vote
    a: str
    b: str
    town_a: str
    town_b: str
    event_id: str


@dataclass
class AgentView:
    agent_id: str
    town: str
    name: str = ""
    role: str = ""
    status: str = "active"
    location: str = ""
    health: float = 1.0
    energy: float = 1.0
    needs: dict[str, float] = field(default_factory=dict)
    items: dict[str, int] = field(default_factory=dict)
    model: str = ""
    history: deque[tuple[int, float, float, float, float]] = field(
        default_factory=lambda: deque(maxlen=12)
    )  # (tick, health, energy, food, wealth)


@dataclass
class TownView:
    town_id: str
    name: str = ""
    tick: int = 0
    sample_tick: int = -1
    connected: bool = False
    nodes: dict[str, dict[str, Any]] = field(default_factory=dict)
    institutions: dict[str, dict[str, Any]] = field(default_factory=dict)
    prices: dict[str, float] = field(default_factory=dict)
    rules_in_force: int = 0
    locations: dict[str, dict[str, Any]] = field(default_factory=dict)
    roads: list[tuple[str, str]] = field(default_factory=list)
    node_low: dict[str, int] = field(default_factory=dict)  # consecutive low samples per node
    founded: dict[str, int] = field(default_factory=dict)  # institution -> founding tick


def norm_prop(text: str) -> str:
    """Same normalisation as the agents' own belief keys (mas.agents.mind._norm), punctuation-free."""
    return " ".join("".join(c for c in text.casefold() if c.isalnum() or c.isspace()).split())


class BeliefChange(NamedTuple):
    tick: int
    town: str
    agent: str
    key: str
    old: float | None
    new: float
    refs: tuple[str, ...]
    event_id: str

    @property
    def social(self) -> bool:
        """Cited only messages (what others said), no own observation, result or memory."""
        return bool(self.refs) and all(r.startswith("msg-") for r in self.refs)


class Society:
    def __init__(self) -> None:
        self.towns: dict[str, TownView] = {}
        self.agents: dict[str, AgentView] = {}
        self.interactions: deque[Interaction] = deque()
        self.actions: deque[tuple[int, str, str, str, str]] = deque()  # tick, town, agent, action, target
        self.production: deque[tuple[int, str, str, str, int]] = deque()  # tick, town, agent, resource, qty
        self.fills: deque[tuple[int, str, str, int]] = deque()  # tick, town, resource, price
        self.commitments: deque[tuple[int, str, str, str]] = deque()  # tick, kind, agent, event_id
        self.promises: deque[tuple[int, str, str, str]] = deque()  # tick, agent, text, event_id
        self.status: deque[tuple[int, str, str, str, str]] = deque()  # tick, town, agent, new, event_id
        self.channels: deque[tuple[int, str, str]] = deque()  # tick, town, channel of each message sent
        # beliefs (LLM agents only; README_EMERGENCE_ENGINE §5): current confidence per agent and
        # proposition, and every change with the evidence the agent cited
        self.beliefs: dict[str, dict[str, float]] = defaultdict(dict)
        self.belief_text: dict[str, str] = {}
        self.belief_changes: deque[BeliefChange] = deque()
        self.orders: dict[str, str] = {}  # order id -> resource
        self.counts: dict[str, int] = defaultdict(int)
        self.max_tick = 0

    # ------------------------------------------------------------------ helpers
    def town(self, t: str) -> TownView:
        if t not in self.towns:
            self.towns[t] = TownView(t)
        return self.towns[t]

    def agent(self, aid: str, town: str) -> AgentView:
        a = self.agents.get(aid)
        if a is None:
            a = self.agents[aid] = AgentView(aid, town)
        return a

    def town_of(self, aid: str) -> str:
        a = self.agents.get(aid)
        if a is not None:
            return a.town
        m = re.match(r"^agent-(town-[a-z0-9]+)-\d+$", aid)
        return m.group(1) if m else "?"

    def price(self, town: str, resource: str) -> float:
        if resource == "coins":
            return 1.0
        return self.town(town).prices.get(resource, 1.0)

    def wealth(self, a: AgentView) -> float:
        return sum(q * self.price(a.town, r) for r, q in a.items.items())

    def active(self, town: str | None = None) -> list[AgentView]:
        return [a for a in self.agents.values() if a.status == "active" and (town is None or a.town == town)]

    def _interact(self, tick: int, kind: str, a: str, b: str, eid: str) -> None:
        if a and b and a != b:
            self.interactions.append(Interaction(tick, kind, a, b, self.town_of(a), self.town_of(b), eid))

    def _trim(self) -> None:
        cut = self.max_tick - WINDOW_KEEP
        queues: tuple[deque[Any], ...] = (
            self.actions, self.production, self.fills, self.commitments, self.promises, self.status,
            self.channels, self.belief_changes,
        )  # fmt: skip
        for q in queues:
            while q and q[0][0] < cut:
                q.popleft()
        while self.interactions and self.interactions[0].tick < cut:
            self.interactions.popleft()

    # ------------------------------------------------------------------ intake
    def apply(self, town: str, e: dict[str, Any]) -> None:
        t = e["event_type"]
        tick = int(e["simulation_tick"])
        p = e.get("payload") or {}
        actor = (e.get("actor") or {}).get("id") or ""
        subject = (e.get("subject") or {}).get("id") or ""
        eid = e["event_id"]
        tv = self.town(town)
        tv.tick = max(tv.tick, tick)
        self.max_tick = max(self.max_tick, tick)
        self.counts[t] += 1

        if t == "town.state_sampled":
            self._sample(town, tv, p)
        elif t == "agent.spawned":
            ident = p.get("identity") or {}
            a = self.agent(ident.get("agent_id", subject or actor), town)
            a.name = ident.get("display_name", a.name)
            a.role = (ident.get("role_ids") or [a.role])[0]
            a.model = ident.get("model_profile_id", a.model)
        elif t == "agent.status_changed":
            aid = subject or actor
            self.agent(aid, town).status = p.get("new", "active")
            self.status.append((tick, town, aid, p.get("new", ""), eid))
        elif t == "agent.migrated_in":
            aid = subject or actor
            self.agent(aid, town).town = town
        elif t == "agent.decision_proposed":
            prop = p.get("proposal") or {}
            params = prop.get("parameters") or {}
            target = prop.get("target_id") or params.get("node_id") or ""
            self.actions.append(
                (tick, town, prop.get("agent_id", actor), prop.get("action_type", ""), target)
            )
        elif t == "communication.message_sent":
            self.channels.append((tick, town, str(p.get("channel", ""))))
            for r in p.get("recipients") or []:
                if isinstance(r, str) and r.startswith("agent-"):
                    self._interact(tick, "message", actor, r, eid)
            text = p.get("text", "")
            if PROMISE.search(text):
                self.promises.append((tick, actor, text[:120], eid))
        elif t == "trade.committed":
            seen = set()
            for tr in p.get("transfers") or []:
                fa = str(tr.get("from_id", "")).removeprefix("agent:")
                ta = str(tr.get("to_id", "")).removeprefix("agent:")
                if fa.startswith("agent-") and ta.startswith("agent-") and (fa, ta) not in seen:
                    seen.add((fa, ta))
                    if (ta, fa) not in seen:
                        self._interact(tick, "trade", fa, ta, eid)
        elif t == "trade.proposal_rejected":
            if actor and subject:
                self._interact(tick, "trade_rejected", actor, subject, eid)
        elif t == "economy.transfer_made":
            if (
                p.get("from_kind") == "agent"
                and p.get("to_kind") == "agent"
                and p.get("kind") in ("gift", "aid")
            ):
                self._interact(tick, "gift", p.get("from_id") or "", p.get("to_id") or "", eid)
        elif t in ("economy.theft_succeeded", "economy.theft_attempted"):
            kind = "theft" if t == "economy.theft_succeeded" else "theft_attempt"
            self._interact(tick, kind, p.get("thief_id", ""), p.get("victim_id", ""), eid)
        elif t == "economy.item_produced":
            for r, q in (p.get("items") or {}).items():
                self.production.append((tick, town, p.get("agent_id", actor), r, int(q)))
        elif t == "economy.order_placed":
            self.orders[p.get("order_id", "")] = p.get("resource", "")
        elif t == "economy.order_filled":
            res = self.orders.get(p.get("order_id", ""))
            if res:
                self.fills.append((tick, town, res, int(p.get("price", 0))))
        elif t in ("commitment.made", "commitment.fulfilled", "commitment.broken"):
            who = p.get("from_agent") or actor or subject
            self.commitments.append((tick, t.split(".")[1], who, eid))
        elif t == "governance.sanction_applied":
            self._interact(tick, "sanction", actor or "institution", p.get("target_id", ""), eid)
        elif t == "agent.belief_updated":
            aid = subject or actor
            key = norm_prop(str(p.get("proposition", "")))
            if key:
                self.belief_text.setdefault(key, str(p.get("proposition", ""))[:120])
                old = self.beliefs[aid].get(key)
                new = 0.0 if p.get("retracted") else float(p.get("new_confidence", 0.0))
                if p.get("retracted"):
                    self.beliefs[aid].pop(key, None)
                else:
                    self.beliefs[aid][key] = new
                refs = [str(r) for r in p.get("evidence_refs") or []]
                self.belief_changes.append(BeliefChange(tick, town, aid, key, old, new, tuple(refs), eid))
        elif t == "institution.founded":
            tv.founded[p.get("institution_id", "")] = tick
        elif t in ("network.peer_connected", "network.peer_disconnected"):
            pass
        if len(self.interactions) % 512 == 0:
            self._trim()

    def _sample(self, town: str, tv: TownView, p: dict[str, Any]) -> None:
        tick = int(p.get("tick", 0))
        tv.sample_tick = tick
        if p.get("display_name"):
            tv.name = p["display_name"]
        if p.get("locations"):
            tv.locations = p["locations"]
            tv.roads = [(str(r[0]), str(r[1])) for r in p.get("roads") or []]
        prices: dict[str, list[int]] = defaultdict(list)
        for by_res in (p.get("prices") or {}).values():
            for r, v in by_res.items():
                prices[r].append(v)
        tv.prices = {r: sum(v) / len(v) for r, v in prices.items()}
        tv.rules_in_force = int(p.get("rules_in_force", 0))
        tv.institutions = p.get("institutions") or {}
        tv.nodes = p.get("nodes") or {}
        for nid, n in tv.nodes.items():
            low = n["capacity"] > 0 and n["level"] / n["capacity"] < 0.2
            tv.node_low[nid] = tv.node_low.get(nid, 0) + 1 if low else 0
        for aid, s in (p.get("agents") or {}).items():
            a = self.agent(aid, town)
            a.town = town
            a.name, a.role, a.status, a.location = s["name"], s["role"], s["status"], s["location"]
            a.health, a.energy = float(s["health"]), float(s["energy"])
            a.needs, a.items, a.model = (
                s.get("needs") or {},
                s.get("items") or {},
                s.get("model_profile_id", ""),
            )
            a.history.append((tick, a.health, a.energy, float(a.items.get("food", 0)), self.wealth(a)))

    # ------------------------------------------------------------------ windows
    def window(self, lo: int, hi: int, town: str | None = None) -> list[Interaction]:
        return [
            i
            for i in self.interactions
            if lo < i.tick <= hi and (town is None or i.town_a == town or i.town_b == town)
        ]
