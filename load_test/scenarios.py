from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LoadScenario:
    name: str
    agent_count: int
    max_operations: int = 100


DEFAULT_SCENARIOS = [
    LoadScenario("100 agents", 100),
    LoadScenario("1,000 agents", 1_000),
    LoadScenario("10,000 agents", 10_000),
]
