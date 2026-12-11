"""Cross-town effects in the World Engine (README_STATE_SYNCHRONIZATION §4-5, M6).

Two engines (town-a, town-b) exchange :class:`CrossTownOut` records through a test channel.
The model check explores every interleaving of deliveries, duplicate deliveries, agent answers
and clock ticks for one trade, and from every reachable state checks that finishing the run
leaves both towns DONE or both ABORTED with resources conserved across the two towns.
"""

from __future__ import annotations

import copy
import itertools
import json
from typing import Any

import pytest

from mas.config.loader import load_town
from mas.contracts.ids import new_id
from mas.contracts.net import CrossTownIn, CrossTownOut
from mas.rng import make_rng
from mas.world import invariants
from mas.world.engine import WorldEngine
from mas.world.setup import build_initial_state
from mas.world.state import Ledger
from tests.helpers import A1, CONFIGS, QUIET, act, grant, result

B1 = "agent-town-b-001"
_env = itertools.count(1)


def engine(town: str, seed: int = 1, **sets: Any) -> WorldEngine:
    cfg = load_town(
        CONFIGS / "towns" / f"{town}.yaml", root=CONFIGS, sets={"population.count": 2, **QUIET, **sets}
    ).config
    e = WorldEngine(cfg, build_initial_state(cfg, seed), seed)
    e.simulation_id = "society-run-001"
    for a in e.state.agents.values():
        a.location = "loc-square"
        key = f"agent:{a.identity.agent_id}"
        if e.state.items(key):
            e.ledger.destroy(key, e.state.items(key), "test")
    e.ledger.take_changes()
    return e


def link(*engines: WorldEngine) -> None:
    for x in engines:
        for y in engines:
            if x is not y:
                x.set_link(y.town_id, True, x.state.tick)


def inbound(src: WorldEngine, out: CrossTownOut) -> CrossTownIn:
    return CrossTownIn(
        from_town=src.town_id,
        kind=out.kind,
        idempotency_key=out.idempotency_key,
        envelope_id=new_id("env", make_rng(0, "env", next(_env))),
        sender_tick=src.state.tick,
        body=out.body,
    )


def pump(a: WorldEngine, b: WorldEngine, rounds: int = 20) -> list[str]:
    """Deliver everything both ways (in order) until nothing is left; returns the keys delivered."""
    seen: list[str] = []
    for _ in range(rounds):
        moved = False
        for src, dst in ((a, b), (b, a)):
            for out in src.take_outbound():
                assert out.to_town == dst.town_id
                dst.receive(inbound(src, out), dst.state.tick)
                seen.append(out.idempotency_key)
                moved = True
        if not moved:
            break
    return seen


def tick(*engines: WorldEngine, n: int = 1) -> None:
    for _ in range(n):
        for x in engines:
            x.advance(x.state.tick + 1)


def totals(*engines: WorldEngine) -> dict[str, int]:
    """Items held by agents, escrow and transit in all towns (resource spots regrow, so not them)."""
    out: dict[str, int] = {}
    for x in engines:
        for key, bucket in x.state.holdings.items():
            if key.startswith("node:"):
                continue
            for r, q in bucket.items():
                out[r] = out.get(r, 0) + q
    return {r: q for r, q in sorted(out.items()) if q}


# ---------------------------------------------------------------- happy paths
ALL_CHANNELS = {
    "communication.channels": [
        "direct",
        "local",
        "group",
        "town_board",
        "cross_town_direct",
        "cross_town_board",
    ]
}


def test_cross_town_message_and_board_post():
    a, b = engine("town-a", **ALL_CHANNELS), engine("town-b", **ALL_CHANNELS)
    link(a, b)
    out = act(a, A1, "communication.send", channel="cross_town_direct", recipients=[B1], text="hello there")
    assert result(out)[0] == "accepted"
    pump(a, b)
    tick(b)
    assert [m.text for m in b.state.agents[B1].inbox] == ["hello there"]
    assert b.state.directory[A1] == "town-a"
    act(b, B1, "communication.send", channel="cross_town_board", text="fair on market day")
    pump(a, b)
    assert a.state.board[-1].text.endswith("fair on market day")


def test_unreachable_town_is_rejected_and_road_closes():
    a = engine("town-a", **{"network.road_closed_after": 3, **ALL_CHANNELS})
    out = act(a, A1, "communication.send", channel="cross_town_direct", recipients=[B1], text="hi")
    assert result(out) == ("rejected", "cross_town_unreachable")
    a.set_link("town-b", True, 0)
    a.set_link("town-b", False, 1)
    assert result(act(a, A1, "communication.send", channel="cross_town_board", text="x"))[0] == "accepted"
    tick(a, n=5)
    assert "the road is closed" in a.observe(A1).other_towns[0]
    assert result(act(a, A1, "communication.send", channel="cross_town_board", text="y")) == (
        "rejected",
        "cross_town_unreachable",
    )


def test_cross_town_trade_commits_and_conserves():
    a, b = engine("town-a"), engine("town-b")
    link(a, b)
    grant(a, A1, {"wood": 5})
    grant(b, B1, {"food": 4})
    before = totals(a, b)
    assert result(act(a, A1, "trade.propose", to=B1, offer={"wood": 3}, request={"food": 2}))[0] == "accepted"
    pump(a, b)
    obs = b.observe(B1)
    assert [t.sender for t in obs.open_trades] == [A1]
    tx = obs.open_trades[0].tx_id
    assert result(act(b, B1, "trade.accept", tx_id=tx))[0] == "accepted"
    pump(a, b)
    assert a.state.xtrades[tx].status == b.state.xtrades[tx].status == "committed"
    tick(a, b, n=a.cfg.economy.cross_town_transport_ticks + 1)
    assert a.state.xtrades[tx].status == b.state.xtrades[tx].status == "done"
    assert a.state.items(f"agent:{A1}") == {"food": 2, "wood": 2}
    assert b.state.items(f"agent:{B1}") == {"food": 2, "wood": 3}
    assert totals(a, b) == before
    assert invariants.check(a.state, a.cfg) == [] and invariants.check(b.state, b.cfg) == []


def test_migration_moves_agent_with_items_and_id():
    sets = {"sync.migration.enabled": True}
    a, b = engine("town-a", **sets), engine("town-b", **sets)
    link(a, b)
    grant(a, A1, {"wood": 2})
    assert result(act(a, A1, "migrate.request", town_id="town-b"))[0] == "accepted"
    assert a.state.agents[A1].identity.status == "migrating"
    pump(a, b)
    assert a.state.agents[A1].identity.status == "removed"
    arrived = b.state.agents[A1]
    assert arrived.identity.status == "active" and arrived.identity.town_id == "town-b"
    assert b.state.items(f"agent:{A1}") == {"wood": 2}
    assert [x.identity.agent_id for x in b.take_arrivals()] == [A1]
    assert {m.status for m in a.state.migrations.values()} == {"done"}
    assert invariants.check(a.state, a.cfg) == [] and invariants.check(b.state, b.cfg) == []


def test_migration_refused_when_disabled_at_destination():
    a, b = engine("town-a", **{"sync.migration.enabled": True}), engine("town-b")
    link(a, b)
    act(a, A1, "migrate.request", town_id="town-b")
    pump(a, b)
    assert a.state.agents[A1].identity.status == "active"
    assert A1 not in b.state.agents


# ---------------------------------------------------------------- model check
SMALL = {
    "sync.trade.propose_ttl": 2,
    "sync.trade.accept_timeout_ticks": 2,
    "economy.cross_town_transport_ticks": 1,
}
MAX_TICKS = 3  # the full scope (5 ticks, accept timeout 3) runs with -m distributed
MAX_COPIES = 2  # each envelope may be processed twice (a duplicate past the inbox, or a crash before ack)


class World:
    """One global state: two towns plus every envelope ever sent and how often it was delivered."""

    def __init__(self, a: WorldEngine, b: WorldEngine, max_ticks: int = MAX_TICKS) -> None:
        self.max_ticks = max_ticks
        self.e = {"town-a": a, "town-b": b}
        self.sent: list[tuple[str, CrossTownOut, int]] = []  # (from, envelope, deliveries)

    def copy(self) -> World:
        w = World.__new__(World)
        w.max_ticks = self.max_ticks
        w.e = {}
        for t, x in self.e.items():
            y = copy.copy(x)  # shares config-derived tables; state and buffers are fresh
            y.state = x.state.model_copy(deep=True)
            y.ledger = Ledger(y.state)
            y._buf, y.outbound, y.arrivals = [], [], []
            w.e[t] = y
        w.sent = list(self.sent)
        return w

    def collect(self) -> None:
        for t, x in self.e.items():
            self.sent += [(t, out, 0) for out in x.take_outbound()]

    def key(self) -> str:
        return json.dumps(
            [
                [x.state.tick, x.state.holdings, {k: v.model_dump() for k, v in x.state.xtrades.items()}]
                for x in self.e.values()
            ]
            + [[f, o.idempotency_key, n] for f, o, n in self.sent],
            sort_keys=True,
        )

    def moves(self) -> list[tuple[str, Any]]:
        out: list[tuple[str, Any]] = []
        for i, (_, _, n) in enumerate(self.sent):
            if n < MAX_COPIES:
                out.append(("deliver", i))
        b = self.e["town-b"]
        for x in b.state.xtrades.values():
            if x.status == "received":
                out += [("accept", x.tx_id), ("reject", x.tx_id)]
        a = self.e["town-a"]
        for x in a.state.xtrades.values():
            if x.status == "proposed":
                out.append(("cancel", x.tx_id))
        for t, x in self.e.items():
            if x.state.tick < self.max_ticks:
                out.append(("tick", t))
        return out

    def apply(self, move: tuple[str, Any]) -> None:
        kind, arg = move
        if kind == "deliver":
            src, out, n = self.sent[arg]
            self.sent[arg] = (src, out, n + 1)
            dst = self.e[out.to_town]
            dst.receive(inbound(self.e[src], out), dst.state.tick)
        elif kind == "accept":
            act(self.e["town-b"], B1, "trade.accept", tx_id=arg)
        elif kind == "reject":
            act(self.e["town-b"], B1, "trade.reject", tx_id=arg)
        elif kind == "cancel":
            act(self.e["town-a"], A1, "trade.cancel", tx_id=arg)
        else:
            x = self.e[arg]
            x.advance(x.state.tick + 1)
        self.collect()

    def finish(self) -> None:
        """Fair completion: deliver everything outstanding, let clocks run, until quiet."""
        for _ in range(40):
            pending = [i for i, (_, _, n) in enumerate(self.sent) if n == 0]
            for i in pending:
                self.apply(("deliver", i))
            for t in self.e:
                self.apply(("tick", t))
            if not pending and all(
                x.status in ("done", "aborted") for e in self.e.values() for x in e.state.xtrades.values()
            ):
                return


def test_trade_protocol_model_check():
    _model_check(SMALL, MAX_TICKS, min_states=200)


@pytest.mark.distributed
def test_trade_protocol_model_check_full_scope():
    _model_check({**SMALL, "sync.trade.accept_timeout_ticks": 3}, 5, min_states=10_000)


def _model_check(sets: dict[str, Any], max_ticks: int, min_states: int) -> None:
    a, b = engine("town-a", **sets), engine("town-b", **sets)
    link(a, b)
    grant(a, A1, {"wood": 3})
    grant(b, B1, {"food": 2})
    start = World(a, b, max_ticks)
    before = totals(a, b)
    assert result(act(a, A1, "trade.propose", to=B1, offer={"wood": 3}, request={"food": 2}))[0] == "accepted"
    start.collect()

    seen: set[str] = set()
    stack = [start]
    outcomes: set[tuple[str, str]] = set()
    while stack:
        w = stack.pop()
        k = w.key()
        if k in seen:
            continue
        seen.add(k)
        # every reachable state can still be finished correctly
        done = w.copy()
        done.finish()
        ea, eb = done.e["town-a"], done.e["town-b"]
        (xa,) = ea.state.xtrades.values()
        xb = next(iter(eb.state.xtrades.values()), None)
        sa, sb = xa.status, xb.status if xb else "aborted"
        assert (sa, sb) in {("done", "done"), ("aborted", "aborted")}, (sa, sb)
        outcomes.add((sa, sb))
        assert totals(ea, eb) == before
        for x in (ea, eb):
            assert invariants.check(x.state, x.cfg) == []
        for move in w.moves():
            nxt = w.copy()
            nxt.apply(move)
            stack.append(nxt)
    assert outcomes == {("done", "done"), ("aborted", "aborted")}
    assert len(seen) > min_states  # the search really explored the interleavings
