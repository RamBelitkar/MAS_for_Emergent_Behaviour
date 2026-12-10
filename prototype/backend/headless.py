"""Run games without the UI and print a summary (for batches of experiment runs).

  python -m backend.headless                  # one mock game
  python -m backend.headless --games 10 --governor --no-steal --label "no-steal"
"""
from __future__ import annotations

import argparse
from collections import Counter

from .config import GameSettings, default_agents
from .runner import EventLog, Game


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=1)
    ap.add_argument("--rounds", type=int, default=30)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--governor", action="store_true")
    ap.add_argument("--no-steal", action="store_true")
    ap.add_argument("--no-chat", action="store_true")
    ap.add_argument("--no-memory", action="store_true")
    ap.add_argument("--label", default="")
    ap.add_argument("--no-log", action="store_true", help="do not write to data/events.db")
    ap.add_argument("--db", default="data/events.db", help="event database (use data/mock.db for mock games)")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--predictor", choices=["heuristic", "learned"], default="heuristic")
    a = ap.parse_args()

    from pathlib import Path
    log = None if a.no_log else EventLog(Path(a.db).resolve())
    for i in range(a.games):
        s = GameSettings(rounds=a.rounds, seed=a.seed + i, governor=a.governor, allow_steal=not a.no_steal,
                         allow_chat=not a.no_chat, memory=not a.no_memory, round_delay=0, predictor=a.predictor, agents=default_agents())
        g = Game(s, log, label=a.label)
        g.run_blocking()
        if a.quiet:
            continue
        types = Counter(e["type"] for e in g.events)
        end = next(e for e in reversed(g.events) if e["type"] == "game_end")
        metrics = next(e for e in reversed(g.events) if e["type"] == "metrics")
        print(f"game {i + 1} seed {s.seed}: survivors {len(end['survivors'])}/{len(s.agents)} {end['survivors']}")
        print(f"  events {len(g.events)}; thefts {types['steal']}, loans {types['lend']}, defaults {types['loan_default']}, "
              f"deaths {types['death']}, alerts {types['alert']}, interventions {types['intervention']}")
        print(f"  alerts by kind {metrics['alerts_by_kind']}")
        print(f"  death prediction {metrics['prediction']}")
        for e in g.events:
            if e["type"] == "death_report":
                print(f"  death of {e['agent']} (round {e['round']}): primary cause {e['primary']}; "
                      + ", ".join(f"{c['who']} {c['how']} ({c['points']})" for c in e["causes"][:3]))


if __name__ == "__main__":
    main()
