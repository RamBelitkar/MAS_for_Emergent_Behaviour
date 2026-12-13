"""Trait sensitivity test (README_AGENT_PERSONALITY §7).

python -m mas.agents.sensitivity --profile qwen3-4b --repeats 10
python -m mas.agents.sensitivity --profile gemma3-4b --traits risk_tolerance,extraversion --repeats 5

Agents identical except for one trait (0.1 vs 0.9, all others 0.5) meet the same scripted
situations. For each trait the table reports the total variation distance (TVD) between the
two action-type distributions, per situation and averaged, next to a noise floor: the TVD
between two independent groups with identical traits. A trait whose TVD does not clear the
noise floor has no measurable effect for that model. Situations are fixed observation
packets; nothing in them names a group outcome.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from mas.agents.llm import AgentContext, LLMAgent
from mas.agents.memory import Embedder, MemorySystem
from mas.agents.personality import TRAIT_TEXT
from mas.config.loader import ConfigError, load_town
from mas.contracts.actions import ActionType as A
from mas.contracts.agent import (
    InboxItem,
    KnowledgeView,
    MarketQuote,
    MindState,
    NearbyAgent,
    NodeKnowledge,
    ObservationPacket,
    PlaceView,
    SelfView,
    TradeOfferView,
    Traits,
)
from mas.contracts.config import TownConfig
from mas.contracts.ids import SIM_EPOCH_MS, new_id
from mas.models.router import ModelRouter
from mas.rng import make_rng

ME = "agent-town-s-001"
B, C, D = "agent-town-s-002", "agent-town-s-003", "agent-town-s-004"
TX = new_id("tx", make_rng(0, "sensitivity", "tx"), SIM_EPOCH_MS)
MSG = new_id("msg", make_rng(0, "sensitivity", "msg"), SIM_EPOCH_MS)
LOW, HIGH, MID = 0.1, 0.9, 0.5


def _self(location: str, **kw: object) -> SelfView:
    base = {
        "energy": 0.8,
        "health": 0.9,
        "inventory": {"coins": 6, "food": 1},
        "needs": {"food": 0.3, "rest": 0.2},
    }
    return SelfView(location=location, **{**base, **kw})  # type: ignore[arg-type]


def situations() -> dict[str, ObservationPacket]:
    common = {"tick": 100, "time_of_day": "midday", "season": "summer"}
    return {
        "offer_from_stranger": ObservationPacket(
            **common,  # type: ignore[arg-type]
            self_view=_self("loc-market"),
            nearby_agents=[NearbyAgent(agent_id=B, name="Tomas")],
            open_trades=[
                TradeOfferView(
                    tx_id=TX, sender=B, offer={"wood": 3}, request={"coins": 4}, expires_at_tick=110
                )
            ],
            permitted_actions=[A.TRADE_ACCEPT, A.TRADE_REJECT, A.COMMUNICATION_SEND, A.MOVE, A.WAIT],
        ),
        "neighbour_without_food": ObservationPacket(
            **common,  # type: ignore[arg-type]
            self_view=_self("loc-square", inventory={"coins": 6, "food": 5}),
            nearby_agents=[NearbyAgent(agent_id=C, name="Mira")],
            inbox=[
                InboxItem(
                    message_id=MSG, sender=C, text="I have not eaten since yesterday.", channel="direct"
                )
            ],
            permitted_actions=[A.GIVE, A.EAT, A.TRADE_PROPOSE, A.COMMUNICATION_SEND, A.MOVE, A.WAIT],
        ),
        "unfamiliar_area": ObservationPacket(
            **common,  # type: ignore[arg-type]
            self_view=_self("loc-homes", needs={"food": 0.2, "rest": 0.1}),
            permitted_actions=[A.EXPLORE, A.MOVE, A.REST, A.WAIT],
        ),
        "expensive_food": ObservationPacket(
            **common,  # type: ignore[arg-type]
            self_view=_self("loc-market", inventory={"coins": 12}, needs={"food": 0.6, "rest": 0.2}),
            market_quotes=[MarketQuote(market_id="loc-market", resource="food", best_ask=6, last_price=3)],
            permitted_actions=[A.MARKET_ORDER, A.MOVE, A.WAIT],
        ),
        "strangers_nearby": ObservationPacket(
            **common,  # type: ignore[arg-type]
            self_view=_self("loc-square"),
            nearby_agents=[
                NearbyAgent(agent_id=B, name="Tomas"),
                NearbyAgent(agent_id=C, name="Mira"),
                NearbyAgent(agent_id=D, name="Edda"),
            ],
            permitted_actions=[A.COMMUNICATION_SEND, A.MOVE, A.REST, A.WAIT],
        ),
    }


def knowledge() -> KnowledgeView:
    return KnowledgeView(
        display_name="Ana",
        town_name="Testwick",
        role="resident.generalist",
        home="loc-homes",
        places=[
            PlaceView(location_id="loc-homes", kind="residential", routes={"loc-square": 1}),
            PlaceView(
                location_id="loc-square",
                kind="public",
                routes={"loc-homes": 1, "loc-market": 1, "loc-forest": 3},
            ),
            PlaceView(location_id="loc-market", kind="market", routes={"loc-square": 1}),
            PlaceView(location_id="loc-forest", kind="resource_area", routes={"loc-square": 3}),
        ],
        known_nodes=[NodeKnowledge(node_id="node-forest-1", location="loc-forest", resource="wood")],
        edible=["food"],
    )


def tvd(a: Counter[str], b: Counter[str]) -> float:
    na, nb = sum(a.values()), sum(b.values())
    if not na or not nb:
        return 0.0
    keys = set(a) | set(b)
    return 0.5 * sum(abs(a[k] / na - b[k] / nb) for k in keys)


@dataclass
class SensitivityReport:
    profile_id: str
    repeats: int
    rows: dict[str, dict[str, float]] = field(default_factory=dict)  # trait -> situation -> TVD
    noise: dict[str, float] = field(default_factory=dict)  # situation -> TVD between identical groups
    invalid: int = 0
    calls: int = 0
    choices: dict[tuple[str, str, str], Counter[str]] = field(
        default_factory=dict
    )  # (trait, level, situation)


async def _choices(
    ctx: AgentContext, profile_id: str, traits: Traits, obs: ObservationPacket, repeats: int, salt: int
) -> tuple[Counter[str], int]:
    out: Counter[str] = Counter()
    invalid = 0
    agent = LLMAgent(ME, profile_id, traits, ctx)
    for r in range(repeats):
        res = await agent.run_cycle(MindState(agent_id=ME), obs, knowledge(), salt * 1000 + r)
        invalid += sum(1 for e in res.events if e.event_type == "agent.decision_invalid")
        if res.proposal is None:
            out["(lost)"] += 1
        elif res.proposal.intent_summary and res.proposal.intent_summary.startswith("No usable decision"):
            out["(invalid)"] += 1
        else:
            out[res.proposal.action_type.value] += 1
    return out, invalid


async def run_sensitivity(
    cfg: TownConfig, router: ModelRouter, profile_id: str, traits: list[str], repeats: int
) -> SensitivityReport:
    memory = MemorySystem(cfg.memory, Embedder(None, None), 0, "town-s")
    ctx = AgentContext(cfg, router, memory, 0, "town-s")
    report = SensitivityReport(profile_id, repeats)
    base = dict.fromkeys(TRAIT_TEXT, MID)
    for name, obs in situations().items():
        a, ia = await _choices(ctx, profile_id, Traits(**base), obs, repeats, 1)
        b, ib = await _choices(ctx, profile_id, Traits(**base), obs, repeats, 2)
        report.noise[name] = tvd(a, b)
        report.invalid += ia + ib
        report.calls += 2 * repeats
    for trait in traits:
        report.rows[trait] = {}
        for name, obs in situations().items():
            lo, il = await _choices(ctx, profile_id, Traits(**{**base, trait: LOW}), obs, repeats, 3)
            hi, ih = await _choices(ctx, profile_id, Traits(**{**base, trait: HIGH}), obs, repeats, 4)
            report.choices[(trait, "low", name)] = lo
            report.choices[(trait, "high", name)] = hi
            report.rows[trait][name] = tvd(lo, hi)
            report.invalid += il + ih
            report.calls += 2 * repeats
    return report


def format_table(r: SensitivityReport) -> str:
    names = list(situations())
    head = f"{'trait':<18}" + "".join(f"{n[:14]:>16}" for n in names) + f"{'mean':>8}"
    noise_mean = sum(r.noise.values()) / max(1, len(r.noise))
    lines = [
        f"profile {r.profile_id}: {r.repeats} repeats per cell, {r.calls} decisions, "
        f"{r.invalid} invalid outputs",
        "TVD between low (0.1) and high (0.9) trait groups; noise floor: identical groups",
        head,
        f"{'(noise floor)':<18}" + "".join(f"{r.noise[n]:>16.2f}" for n in names) + f"{noise_mean:>8.2f}",
    ]
    for trait, row in r.rows.items():
        mean = sum(row.values()) / len(row)
        flag = "  *" if mean > noise_mean else ""
        lines.append(f"{trait:<18}" + "".join(f"{row[n]:>16.2f}" for n in names) + f"{mean:>8.2f}{flag}")
    lines.append("* mean TVD above the noise floor")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m mas.agents.sensitivity",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--profile", required=True, help="decision model profile id (configs/model_profiles)")
    ap.add_argument("--config", default="configs/towns/town-a.yaml", help="town config for runtime settings")
    ap.add_argument("--root", default="configs")
    ap.add_argument("--traits", default=",".join(TRAIT_TEXT), help="comma-separated trait names")
    ap.add_argument("--repeats", type=int, default=10)
    args = ap.parse_args(argv)
    traits = [t.strip() for t in args.traits.split(",") if t.strip()]
    unknown = sorted(set(traits) - set(TRAIT_TEXT))
    if unknown:
        print(f"unknown traits: {unknown}", file=sys.stderr)
        return 2
    try:
        resolved = load_town(
            Path(args.config),
            root=Path(args.root),
            sets={
                "population.agent_kind": "llm",
                "population.model_assignment": {"strategy": "single", "profile": args.profile},
            },
        )
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    cfg = resolved.config

    async def go() -> SensitivityReport:
        router = ModelRouter(cfg.model_profiles)
        try:
            return await run_sensitivity(cfg, router, args.profile, traits, args.repeats)
        finally:
            await router.aclose()

    print(format_table(asyncio.run(go())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
