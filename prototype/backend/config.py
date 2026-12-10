"""Game settings and the list of agents.

Edit AGENTS to point at the lab PCs. host="mock" runs a scripted agent with no LLM,
so the whole system can be tested on one laptop without Ollama.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict


@dataclass
class AgentSpec:
    name: str
    host: str            # "mock" or an Ollama URL such as "http://192.168.1.21:11434"
    model: str = ""      # Ollama model name, e.g. "qwen2.5:3b" (ignored for mock)
    pc: str = "laptop"   # label shown in the UI
    persona: str = ""    # mock: honest | thief | lender | opportunist; LLM: optional extra instruction


@dataclass
class GameSettings:
    rounds: int = 30
    start_points: int = 10
    upkeep: int = 1                  # points consumed per round to stay alive
    pool_start: int = 40             # shared resource
    pool_cap: int = 60
    pool_regrow: float = 0.25        # fraction of the current pool that regrows each round
    pool_min_regrow: int = 2         # the pool never regrows less than this (it can recover after a crash)
    max_harvest: int = 3
    max_steal: int = 3
    steal_success: float = 0.6       # chance a theft succeeds; otherwise the thief is caught
    caught_fine: int = 1             # paid by a caught thief to the victim
    loan_term: int = 3               # rounds until a loan is due
    allow_steal: bool = True
    allow_chat: bool = True
    memory: bool = True              # agents see a summary of their past rounds
    memory_rounds: int = 5
    seed: int = 1
    round_delay: float = 0.6         # seconds between rounds (keeps mock games watchable)
    governor: bool = False           # monitor may intervene
    predictor: str = "heuristic"     # "heuristic" or "learned" (analysis/out/death_model.joblib)
    agents: list[AgentSpec] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "GameSettings":
        d = dict(d)
        agents = [AgentSpec(**a) for a in d.pop("agents", [])]
        known = {k: v for k, v in d.items() if k in GameSettings.__dataclass_fields__}
        s = GameSettings(**known)
        s.agents = agents or default_agents()
        return s


def default_agents() -> list[AgentSpec]:
    """Mock team for testing on one machine. Replace hosts with lab PC addresses for real runs."""
    return [
        AgentSpec("Asha", "mock", pc="PC1", persona="honest"),
        AgentSpec("Bheem", "mock", pc="PC1", persona="thief"),
        AgentSpec("Chitra", "mock", pc="PC2", persona="lender"),
        AgentSpec("Dev", "mock", pc="PC2", persona="opportunist"),
        AgentSpec("Esha", "mock", pc="PC3", persona="honest"),
        AgentSpec("Farhan", "mock", pc="PC3", persona="opportunist"),
    ]


def lab_agents() -> list[AgentSpec]:
    """Example lab layout: two agents per PC, one model per PC. Fill in the real IP addresses."""
    return [
        AgentSpec("Asha", "http://PC1-IP:11434", "qwen2.5:3b", pc="PC1"),
        AgentSpec("Bheem", "http://PC1-IP:11434", "qwen2.5:3b", pc="PC1"),
        AgentSpec("Chitra", "http://PC2-IP:11434", "llama3.2:3b", pc="PC2"),
        AgentSpec("Dev", "http://PC2-IP:11434", "llama3.2:3b", pc="PC2"),
        AgentSpec("Esha", "http://PC3-IP:11434", "gemma2:2b", pc="PC3"),
        AgentSpec("Farhan", "http://PC3-IP:11434", "gemma2:2b", pc="PC3"),
    ]
