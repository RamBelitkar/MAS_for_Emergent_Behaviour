"""Voting methods as pure functions over ballots (README_GOVERNANCE §4).

``decide(method, eligible, votes, quorum)`` returns ``(result, tally)``. Turnout counts every
ballot cast (abstentions included) against the eligible voters; below the quorum the result is
``no_quorum``. ``founder`` and ``office_holder`` use majority among their (smaller) electorate.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

DecisionResult = Literal["passed", "failed", "no_quorum"]


def tally(votes: Mapping[str, str]) -> dict[str, int]:
    out = {"yes": 0, "no": 0, "abstain": 0}
    for choice in votes.values():
        out[choice] += 1
    return out


def decide(
    method: str, eligible: int, votes: Mapping[str, str], quorum: float
) -> tuple[DecisionResult, dict[str, int]]:
    t = tally(votes)
    cast = t["yes"] + t["no"] + t["abstain"]
    if eligible <= 0:
        return "failed", t
    if cast / eligible < quorum or cast == 0:
        return "no_quorum", t
    yes, no = t["yes"], t["no"]
    if method in ("majority", "founder", "office_holder"):
        passed = yes > no
    elif method == "supermajority":
        passed = yes > 0 and 3 * yes >= 2 * (yes + no)
    elif method == "consensus":
        passed = yes > 0 and no == 0
    else:
        raise ValueError(f"unknown voting method {method!r}")
    return ("passed" if passed else "failed"), t


def all_voted(eligible: list[str], votes: Mapping[str, str]) -> bool:
    return bool(eligible) and all(v in votes for v in eligible)
