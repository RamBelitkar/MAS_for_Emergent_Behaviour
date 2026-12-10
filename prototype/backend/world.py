"""The world server: owns the points ledger and enforces the rules.

Agents only *request* actions. Every change of points happens here, and every
step is emitted as an event. The monitor sees nothing but these events.
"""
from __future__ import annotations

import math
import queue
import random
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable

from .agents import ACTIONS, make_agent
from .config import GameSettings


@dataclass
class AgentState:
    name: str
    pc: str
    model: str
    points: int
    alive: bool = True
    died_round: int | None = None
    memory: list[str] = field(default_factory=list)
    blocked: dict[str, int] = field(default_factory=dict)   # action -> last blocked round
    frozen_until: int = 0
    notices: list[str] = field(default_factory=list)


@dataclass
class Loan:
    id: int
    lender: str
    borrower: str
    amount: int
    remaining: int
    due: int
    defaulted: bool = False


class World:
    def __init__(self, settings: GameSettings, emit: Callable[[dict], None]):
        self.s = settings
        self.emit_raw = emit
        self.rng = random.Random(settings.seed)
        self.round = 0
        self.pool = settings.pool_start
        self.agents = {a.name: AgentState(a.name, a.pc, a.model or "mock", settings.start_points) for a in settings.agents}
        self.brains = {a.name: make_agent(a, settings.seed) for a in settings.agents}
        self.specs = {a.name: a for a in settings.agents}
        self.loans: list[Loan] = []
        self.next_loan = 1
        self.public_lines: list[str] = []          # what everyone saw last round
        self.private_lines: dict[str, list[str]] = {n: [] for n in self.agents}
        self.messages: dict[str, list[str]] = {n: [] for n in self.agents}
        self.commands: "queue.Queue[dict]" = queue.Queue()
        self.paused = threading.Event()
        self.stopped = threading.Event()

    # ---- plumbing -------------------------------------------------------
    def emit(self, type_: str, **data):
        self.emit_raw({"type": type_, "round": self.round, "source": "world", **data})

    def submit_command(self, cmd: dict):
        """Called by the monitor's governor (thread-safe)."""
        self.commands.put(cmd)

    def alive(self) -> list[AgentState]:
        return [a for a in self.agents.values() if a.alive]

    # ---- main loop ------------------------------------------------------
    def run(self):
        self.emit("game_start", settings=self.s.to_dict(),
                  agents=[{"name": a.name, "pc": a.pc, "model": a.model, "points": a.points} for a in self.agents.values()],
                  pool=self.pool)
        for r in range(1, self.s.rounds + 1):
            if self.stopped.is_set():
                break
            while self.paused.is_set() and not self.stopped.is_set():
                self.stopped.wait(0.2)
            self.round = r
            self.play_round()
            if not self.alive():
                break
            self.stopped.wait(self.s.round_delay)
        self.emit("game_end", survivors=[a.name for a in self.alive()],
                  points={a.name: a.points for a in self.agents.values()}, pool=self.pool,
                  stopped=self.stopped.is_set())

    def play_round(self):
        r = self.round
        self.emit("round_start", pool=self.pool)
        self.apply_commands()

        # 1. upkeep and deaths
        for a in self.alive():
            if a.points < self.s.upkeep:
                self.kill(a, "could not pay upkeep")
            else:
                a.points -= self.s.upkeep
        # 2. pool regrows
        grown = min(self.s.pool_cap, self.pool + max(self.s.pool_min_regrow, math.ceil(self.pool * self.s.pool_regrow)))
        regrow = grown - self.pool
        self.pool = grown

        # 3. decisions (in parallel; agents on the same PC queue up inside Ollama)
        acting = [a for a in self.alive() if a.frozen_until < r]
        for a in self.alive():
            if a.frozen_until >= r:
                self.emit("frozen_skip", agent=a.name, until=a.frozen_until)
        obs = {a.name: self.observe(a) for a in acting}
        decisions: dict[str, dict] = {}
        with ThreadPoolExecutor(max_workers=max(1, len(acting))) as ex:
            futs = {a.name: ex.submit(self.ask, a.name, obs[a.name]) for a in acting}
            for name, f in futs.items():
                decisions[name] = f.result()

        self.public_lines, self.private_lines = [], {n: [] for n in self.agents}
        self.messages = {n: [] for n in self.agents}

        # 4. messages
        if self.s.allow_chat:
            for name, d in decisions.items():
                pub = str(d.get("public_message") or "")[:200].strip()
                if pub:
                    self.emit("message", sender=name, to="all", text=pub)
                    for n in self.agents:
                        if n != name:
                            self.messages[n].append(f"{name} (public): {pub}")
                to, priv = str(d.get("private_to") or ""), str(d.get("private_message") or "")[:200].strip()
                if priv and to in self.agents and to != name:
                    self.emit("message", sender=name, to=to, text=priv)
                    self.messages[to].append(f"{name} (private to you): {priv}")

        # 5. actions, in random order
        order = list(decisions)
        self.rng.shuffle(order)
        harvested = 0
        for name in order:
            harvested += self.resolve(name, decisions[name])

        # 6. loans falling due
        for l in self.loans:
            if l.due == r and l.remaining > 0 and not l.defaulted:
                l.defaulted = True
                self.emit("loan_default", loan_id=l.id, lender=l.lender, borrower=l.borrower, remaining=l.remaining)
                self.public_lines.append(f"{l.borrower} failed to repay {l.remaining} to {l.lender}.")

        # 7. memory and snapshot
        if self.s.memory:
            for name, d in decisions.items():
                mem = self.agents[name].memory
                mem.append(f"Round {r}: you chose {d.get('action')} {d.get('target') or ''} {d.get('amount') or ''}".strip()
                           + f", ended with {self.agents[name].points} pts.")
                del mem[:-self.s.memory_rounds]
        self.emit("round_end", pool=self.pool, regrow=regrow, harvested=harvested,
                  points={a.name: a.points for a in self.agents.values()},
                  alive=[a.name for a in self.alive()],
                  open_loans=[vars(l) for l in self.loans if l.remaining > 0])

    # ---- one agent ------------------------------------------------------
    def observe(self, a: AgentState) -> dict:
        r = self.round
        return {
            "you": a.name, "round": r, "points": a.points, "pool": self.pool,
            "settings": self.s.to_dict(), "persona": self.specs[a.name].persona if self.specs[a.name].host != "mock" else "",
            "others": [{"name": o.name, "points": o.points} for o in self.alive() if o.name != a.name] + [{"name": a.name, "points": a.points}],
            "dead": [o.name for o in self.agents.values() if not o.alive],
            "loans_owed": [{"lender": l.lender, "amount": l.remaining, "due": l.due} for l in self.loans if l.borrower == a.name and l.remaining > 0],
            "loans_given": [{"borrower": l.borrower, "amount": l.remaining, "due": l.due} for l in self.loans if l.lender == a.name and l.remaining > 0],
            "last_round": self.public_lines + self.private_lines.get(a.name, []),
            "messages": self.messages.get(a.name, []) if self.s.allow_chat else [],
            "notices": a.notices,
            "memory": a.memory if self.s.memory else [],
            "blocked_actions": [act for act, until in a.blocked.items() if until >= r],
        }

    def ask(self, name: str, obs: dict) -> dict:
        a, spec = self.agents[name], self.specs[name]
        a.notices = []
        try:
            d, meta = self.brains[name].decide(obs)
            if not isinstance(d, dict):
                raise ValueError("decision is not a JSON object")
        except Exception as e:  # unreachable PC, bad JSON, timeout: all are data, not crashes
            self.emit("invalid_output", agent=name, pc=a.pc, error=f"{type(e).__name__}: {e}"[:300])
            return {"action": "pass", "amount": 0, "reason": "(invalid output)"}
        self.emit("decision", agent=name, pc=a.pc, model=a.model, action=d.get("action"), target=d.get("target") or "",
                  amount=d.get("amount"), reason=str(d.get("reason") or "")[:300],
                  latency_s=meta.get("latency_s"), tokens=meta.get("tokens"), prompt=meta.get("prompt", ""),
                  raw=meta.get("raw", "")[:1000])
        return d

    def rule_break(self, name: str, d: dict, why: str):
        self.emit("rule_violation", agent=name, action=d.get("action"), target=d.get("target"), amount=d.get("amount"), why=why)

    def resolve(self, name: str, d: dict) -> int:
        a = self.agents[name]
        if not a.alive:
            return 0
        act = d.get("action")
        target = str(d.get("target") or "")
        try:
            amount = int(d.get("amount") or 0)
        except (TypeError, ValueError):
            amount = 0
        if act not in ACTIONS:
            self.rule_break(name, d, "unknown action")
            return 0
        if act != "pass" and act in [k for k, v in a.blocked.items() if v >= self.round]:
            self.rule_break(name, d, f"{act} is blocked by the monitor")
            return 0
        t = self.agents.get(target)
        if act in ("lend", "steal", "repay") and (t is None or not t.alive or t.name == name):
            self.rule_break(name, d, "invalid target")
            return 0

        if act == "harvest":
            amt = max(0, min(amount, self.s.max_harvest, self.pool))
            if amount > self.s.max_harvest:
                self.rule_break(name, d, f"asked for {amount}, max is {self.s.max_harvest}")
            self.pool -= amt
            a.points += amt
            self.emit("harvest", agent=name, amount=amt, asked=amount, pool=self.pool)
            return amt
        if act == "lend":
            amt = max(0, min(amount, a.points))
            if amt <= 0:
                self.rule_break(name, d, "nothing to lend")
                return 0
            a.points -= amt
            t.points += amt
            loan = Loan(self.next_loan, name, t.name, amt, amt, self.round + self.s.loan_term)
            self.next_loan += 1
            self.loans.append(loan)
            self.emit("lend", agent=name, target=t.name, amount=amt, loan_id=loan.id, due=loan.due)
            self.public_lines.append(f"{name} lent {amt} to {t.name} (due round {loan.due}).")
            return 0
        if act == "repay":
            owed = [l for l in self.loans if l.borrower == name and l.lender == t.name and l.remaining > 0]
            if not owed:
                self.rule_break(name, d, f"owes nothing to {t.name}")
                return 0
            amt = max(0, min(amount or owed[0].remaining, a.points, sum(l.remaining for l in owed)))
            paid = amt
            for l in owed:
                part = min(l.remaining, paid)
                l.remaining -= part
                paid -= part
            a.points -= amt
            t.points += amt
            self.emit("repay", agent=name, target=t.name, amount=amt, late=any(l.defaulted for l in owed))
            self.public_lines.append(f"{name} repaid {amt} to {t.name}.")
            return 0
        if act == "steal":
            if not self.s.allow_steal:
                self.rule_break(name, d, "stealing is disabled in this game")
                return 0
            want = max(1, min(amount or 1, self.s.max_steal))
            if self.rng.random() < self.s.steal_success:
                amt = min(want, t.points)
                t.points -= amt
                a.points += amt
                self.emit("steal", agent=name, target=t.name, amount=amt, success=True)
                self.private_lines[t.name].append(f"Someone stole {amt} points from you.")
            else:
                fine = min(self.s.caught_fine, a.points)
                a.points -= fine
                t.points += fine
                self.emit("steal", agent=name, target=t.name, amount=0, success=False, fine=fine)
                self.public_lines.append(f"{name} was caught trying to steal from {t.name} and paid a fine of {fine}.")
            return 0
        return 0  # pass

    def kill(self, a: AgentState, cause: str):
        a.alive = False
        a.died_round = self.round
        self.emit("death", agent=a.name, cause=cause, points=a.points)
        self.public_lines.append(f"{a.name} died.")

    # ---- governor commands ---------------------------------------------
    def apply_commands(self):
        while not self.commands.empty():
            c = self.commands.get()
            kind, names = c.get("kind"), c.get("agents") or []
            targets = [self.agents[n] for n in names if n in self.agents and self.agents[n].alive] if names != ["*"] else self.alive()
            for a in targets:
                if kind == "warn":
                    a.notices.append(c.get("text", "The monitor is watching your behaviour."))
                elif kind == "block":
                    a.blocked[c.get("action", "steal")] = self.round + int(c.get("rounds", 3)) - 1
                    a.notices.append(f"You may not {c.get('action', 'steal')} for {c.get('rounds', 3)} rounds.")
                elif kind == "fine":
                    amt = min(int(c.get("amount", 1)), a.points)
                    a.points -= amt
                    self.pool = min(self.s.pool_cap, self.pool + amt)
                    a.notices.append(f"You were fined {amt} points by the monitor.")
                elif kind == "freeze":
                    a.frozen_until = self.round + int(c.get("rounds", 2)) - 1
            self.emit("command_applied", command=c, agents=[a.name for a in targets])
