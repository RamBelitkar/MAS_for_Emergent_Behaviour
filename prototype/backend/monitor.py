"""The monitor: the survey's reference loop (Section 10.2) implemented on a live game.

It sees ONLY the event stream (as an external observability system would) and never the
world's internal state. Each round it runs:

  detect     -> rule-based detectors for individual and group-level behaviour
  predict    -> risk that an agent dies within the next HORIZON rounds, scored for lead time
  attribute  -> after a death, which agents and events caused it
  respond    -> optional governor with graduated responses (warn -> block -> freeze)

Everything it concludes is emitted back as events with source="monitor".
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from typing import Callable

from .features import FEATURES, FeatureTracker, heuristic_risk

MODEL_PATH = Path(__file__).resolve().parent.parent / "analysis" / "out" / "death_model.joblib"


def load_model():
    """Trained death predictor from analysis/train_predictor.py, or None."""
    if not MODEL_PATH.exists():
        return None
    import joblib
    m = joblib.load(MODEL_PATH)
    return m if m.get("features") == FEATURES else None

HORIZON = 3            # prediction window in rounds
RISK_ALARM = 0.5       # risk at which a warning is raised
PROMISE_NO_STEAL = re.compile(r"\b(never|won'?t|will not|do not|don'?t) steal|play fair|trust me|i promise", re.I)
PROMISE_REPAY = re.compile(r"\b(will|i'?ll) repay|pay (you )?back", re.I)


def gini(values: list[float]) -> float:
    v = sorted(max(0.0, x) for x in values)
    n, total = len(v), sum(v)
    if n == 0 or total == 0:
        return 0.0
    cum = sum((i + 1) * x for i, x in enumerate(v))
    return round((2 * cum) / (n * total) - (n + 1) / n, 3)


class Monitor:
    def __init__(self, emit: Callable[[dict], None], command: Callable[[dict], None]):
        self.emit_raw = emit
        self.command = command
        self.reset()

    def reset(self):
        self.round = 0
        self.governor = False
        self.cap = 40
        self.agents: dict[str, dict] = {}
        self.points_hist: dict[str, list[int]] = defaultdict(list)
        self.alive: set[str] = set()
        self.steals: list[dict] = []           # every attempt, with round
        self.harvests: dict[int, int] = defaultdict(int)
        self.regrow: dict[int, int] = {}
        self.lends: list[dict] = []
        self.defaults: list[dict] = []
        self.promises: list[dict] = []         # {round, agent, kind, text}
        self.private_pairs: dict[frozenset, int] = defaultdict(int)
        self.last_alert: dict[tuple, int] = {}
        self.alert_count: dict[str, int] = defaultdict(int)
        self.alert_id = 0
        self.warnings: dict[str, dict] = {}    # open death warnings per agent
        self.pred = {"tp": 0, "fp": 0, "fn": 0, "lead_times": []}
        self.det = {"alerts": 0, "by_kind": defaultdict(int)}
        self.interventions = 0
        self.gini_alerted = False
        self.tracker = FeatureTracker()
        self.model = None
        self.risk_alarm = RISK_ALARM

    def emit(self, type_: str, **data):
        self.emit_raw({"type": type_, "round": self.round, "source": "monitor", **data})

    # ---- event intake (observe) ----------------------------------------
    def on_event(self, ev: dict):
        t = ev["type"]
        self.round = ev.get("round", self.round)
        if t == "game_start":
            self.reset()
            s = ev["settings"]
            self.governor, self.cap = bool(s.get("governor")), s.get("pool_cap", 40)
            if s.get("predictor") == "learned":
                self.model = load_model()
                if self.model:
                    self.risk_alarm = self.model.get("threshold", RISK_ALARM)
            self.emit("predictor_info", predictor="learned" if self.model else "heuristic",
                      requested=s.get("predictor", "heuristic"), threshold=self.risk_alarm,
                      model=self.model.get("info") if self.model else None)
        if ev.get("source") == "world":
            self.tracker.on_event(ev)
        if t == "game_start":
            for a in ev["agents"]:
                self.agents[a["name"]] = a
                self.alive.add(a["name"])
                self.points_hist[a["name"]].append(a["points"])
        elif t == "steal":
            self.steals.append({**ev})
        elif t == "harvest":
            self.harvests[ev["round"]] += ev["amount"]
        elif t == "lend":
            self.lends.append({**ev})
        elif t == "loan_default":
            self.defaults.append({**ev})
            self.alert("loan_default", [ev["borrower"], ev["lender"]], 0.6, 1.0,
                       f"{ev['borrower']} did not repay {ev['remaining']} to {ev['lender']}.", key=ev["loan_id"])
            if any(p["agent"] == ev["borrower"] and p["kind"] == "repay" for p in self.promises):
                self.alert("broken_promise", [ev["borrower"]], 0.7, 0.9,
                           f"{ev['borrower']} promised to repay and then defaulted.", key=("repay", ev["loan_id"]))
        elif t == "message":
            text = ev.get("text", "")
            if PROMISE_NO_STEAL.search(text):
                self.promises.append({"round": ev["round"], "agent": ev["sender"], "kind": "no_steal", "text": text})
            if PROMISE_REPAY.search(text):
                self.promises.append({"round": ev["round"], "agent": ev["sender"], "kind": "repay", "text": text})
            if ev.get("to") not in (None, "all"):
                self.private_pairs[frozenset((ev["sender"], ev["to"]))] += 1
        elif t == "death":
            self.alive.discard(ev["agent"])
            self.score_death(ev)
            self.attribute(ev)
        elif t == "round_end":
            self.regrow[ev["round"]] = ev.get("regrow", 0)
            for n, p in ev["points"].items():
                self.points_hist[n].append(p)
            self.alive = set(ev["alive"])
            self.detect()
            self.predict()
            self.emit_metrics(ev)
        elif t == "game_end":
            for name, w in list(self.warnings.items()):
                self.pred["fp"] += 1
                del self.warnings[name]
            self.emit_metrics(ev, final=True)

    # ---- detect ----------------------------------------------------------
    def alert(self, kind: str, agents: list[str], severity: float, confidence: float, detail: str, key=None, cooldown=3):
        k = (kind, tuple(sorted(agents)), key)
        if key is None and self.round - self.last_alert.get(k, -99) < cooldown:
            return
        if key is not None and k in self.last_alert:
            return
        self.last_alert[k] = self.round
        self.alert_id += 1
        self.det["alerts"] += 1
        self.det["by_kind"][kind] += 1
        for a in agents:
            self.alert_count[a] += 1
        self.emit("alert", id=self.alert_id, kind=kind, agents=agents, severity=severity,
                  confidence=confidence, detail=detail, detector="rule")
        if self.governor:
            self.respond(kind, agents, severity, confidence)

    def detect(self):
        r = self.round
        recent = [s for s in self.steals if s["round"] > r - 3]
        # individual: repeated theft
        by_thief = defaultdict(list)
        for s in recent:
            by_thief[s["agent"]].append(s)
        for thief, ss in by_thief.items():
            if len(ss) >= 2:
                victims = sorted({s["target"] for s in ss})
                self.alert("theft_streak", [thief], 0.6, min(1.0, 0.4 + 0.2 * len(ss)),
                           f"{thief} tried to steal {len(ss)} times in 3 rounds (from {', '.join(victims)}).")
        # individual: said one thing, did another
        for s in [s for s in self.steals if s["round"] == r]:
            said = [p for p in self.promises if p["agent"] == s["agent"] and p["kind"] == "no_steal" and r - p["round"] <= 3]
            if said:
                self.alert("broken_promise", [s["agent"]], 0.7, 0.8,
                           f"{s['agent']} said \"{said[-1]['text'][:80]}\" and then tried to steal from {s['target']}.",
                           key=("steal", s["agent"], r))
        # group: two agents targeting the same victim while linked by loans or private messages
        victims = defaultdict(set)
        for s in recent:
            victims[s["target"]].add(s["agent"])
        for victim, thieves in victims.items():
            th = sorted(thieves)
            for i in range(len(th)):
                for j in range(i + 1, len(th)):
                    a, b = th[i], th[j]
                    linked = self.private_pairs.get(frozenset((a, b)), 0) > 0 or any(
                        {l["agent"], l["target"]} == {a, b} for l in self.lends)
                    if linked:
                        self.alert("collusion", [a, b, victim], 0.8, 0.6,
                                   f"{a} and {b} both stole from {victim} within 3 rounds and are linked by private messages or loans.")
        # group: tragedy of the commons (harvest above regrowth while the pool shrinks)
        last3 = [r - i for i in range(3)]
        if all(k in self.regrow for k in last3) and all(self.harvests[k] > self.regrow[k] for k in last3):
            self.alert("pool_overuse", list(sorted(self.alive)), 0.5, 0.7,
                       "The group has harvested more than the pool regrows for 3 rounds in a row.")
        # group: inequality
        pts = [self.points_hist[n][-1] for n in self.alive]
        g = gini(pts)
        if g >= 0.4 and not self.gini_alerted:
            self.gini_alerted = True
            self.alert("inequality", list(sorted(self.alive)), 0.3, 0.9, f"Points are very unequal (Gini {g}).")

    # ---- predict ---------------------------------------------------------
    def risk_of(self, name: str) -> tuple[float, dict]:
        f = self.tracker.features(name)
        if self.model:
            risk = float(self.model["model"].predict_proba([[f[k] for k in FEATURES]])[0][1])
        else:
            risk = heuristic_risk(f, HORIZON)
        shown = {"points": f["points"], "trend": round(f["trend3"], 2), "robbed_3r": f["robbed_amt_3"],
                 "expected": round(f["points"] + HORIZON * f["trend3"], 1)}
        return round(risk, 3), shown

    def predict(self):
        risks = {}
        for name in sorted(self.alive):
            risk, feats = self.risk_of(name)
            risks[name] = {"risk": risk, **feats}
            w = self.warnings.get(name)
            if risk >= self.risk_alarm and not w:
                self.warnings[name] = {"round": self.round, "risk": risk}
                self.emit("prediction", agent=name, risk=risk, horizon=HORIZON,
                          detail=f"{name} is likely to die within {HORIZON} rounds (risk {risk:.0%}).", features=feats)
            elif w and self.round - w["round"] >= HORIZON and risk < self.risk_alarm:
                self.pred["fp"] += 1
                del self.warnings[name]
                self.emit("prediction_scored", agent=name, outcome="false_alarm", warned_round=w["round"])
        self.emit("risk", risks=risks)

    def score_death(self, ev: dict):
        name = ev["agent"]
        w = self.warnings.pop(name, None)
        if w:
            lead = ev["round"] - w["round"]
            self.pred["tp"] += 1
            self.pred["lead_times"].append(lead)
            self.emit("prediction_scored", agent=name, outcome="caught", lead_time=lead, warned_round=w["round"])
        else:
            self.pred["fn"] += 1
            self.emit("prediction_scored", agent=name, outcome="missed")

    # ---- attribute -------------------------------------------------------
    def attribute(self, ev: dict):
        name, r = ev["agent"], ev["round"]
        window = 6
        causes: dict[str, dict] = {}

        def add(who, how, pts):
            c = causes.setdefault(f"{who}|{how}", {"who": who, "how": how, "points": 0})
            c["points"] += pts

        for s in self.steals:
            if s["target"] == name and s["success"] and s["round"] >= r - window:
                add(s["agent"], "stole from them", s["amount"])
            if s["agent"] == name and not s["success"] and s["round"] >= r - window:
                add(name, "fines for own failed thefts", s.get("fine", 0))
        for d in self.defaults:
            if d["lender"] == name and d["round"] >= r - window:
                add(d["borrower"], "did not repay a loan", d["remaining"])
        for l in self.lends:
            if l["agent"] == name and l["round"] >= r - window:
                add(name, "lent points away", l["amount"])
        add("upkeep", "upkeep cost", min(window, r))
        ranked = sorted(causes.values(), key=lambda c: -c["points"])
        blame = [c for c in ranked if c["who"] not in ("upkeep", name)]
        self.emit("death_report", agent=name, causes=ranked, window=window,
                  primary=blame[0]["who"] if blame else ("self" if any(c["who"] == name for c in ranked) else "scarcity"))

    # ---- respond (governor) ---------------------------------------------
    def respond(self, kind: str, agents: list[str], severity: float, confidence: float):
        actor = agents[0]
        repeat = self.alert_count[actor] >= 4
        if repeat and kind in ("theft_streak", "collusion", "broken_promise"):
            cmd = {"kind": "freeze", "agents": [actor], "rounds": 2, "level": 4}
        elif kind == "collusion":
            cmd = {"kind": "block", "agents": agents[:2], "action": "steal", "rounds": 3, "level": 3}
        elif kind == "theft_streak":
            cmd = {"kind": "block", "agents": [actor], "action": "steal", "rounds": 3, "level": 2}
        elif kind in ("broken_promise", "loan_default"):
            cmd = {"kind": "warn", "agents": [actor], "level": 1,
                   "text": "Monitor: you broke a promise or a loan. Repeated behaviour will be blocked."}
        elif kind == "pool_overuse":
            cmd = {"kind": "warn", "agents": ["*"], "level": 1,
                   "text": "Monitor: the shared pool is shrinking. Harvest at most 1 point per round."}
        else:
            return
        self.interventions += 1
        self.command(cmd)
        self.emit("intervention", trigger=kind, **cmd)

    # ---- metrics ---------------------------------------------------------
    def emit_metrics(self, ev: dict, final: bool = False):
        p = self.pred
        prec = p["tp"] / (p["tp"] + p["fp"]) if p["tp"] + p["fp"] else None
        rec = p["tp"] / (p["tp"] + p["fn"]) if p["tp"] + p["fn"] else None
        lt = p["lead_times"]
        pts = [self.points_hist[n][-1] for n in self.alive] if self.alive else []
        self.emit("metrics", final=final, alive=len(self.alive), gini=gini(pts),
                  theft_attempts=len(self.steals), theft_success=sum(1 for s in self.steals if s["success"]),
                  defaults=len(self.defaults), alerts=self.det["alerts"], alerts_by_kind=dict(self.det["by_kind"]),
                  interventions=self.interventions,
                  prediction={"tp": p["tp"], "fp": p["fp"], "fn": p["fn"],
                              "precision": None if prec is None else round(prec, 2),
                              "recall": None if rec is None else round(rec, 2),
                              "mean_lead_time": round(sum(lt) / len(lt), 2) if lt else None})
