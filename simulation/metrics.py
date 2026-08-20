from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from enum import Enum


@dataclass
class SimulationMetrics:
    agent_seconds: float = 0.0
    connected_seconds: float = 0.0
    calls_initiated: int = 0
    calls_connected: int = 0
    calls_failed: int = 0
    pacing_recommendations: list[int] = field(default_factory=list)
    safety_decisions: list[str] = field(default_factory=list)

    def record_cycle(self, connection: sqlite3.Connection, recommendation: int, decision: Enum | str) -> None:
        self.pacing_recommendations.append(recommendation)
        self.safety_decisions.append(decision.value if isinstance(decision, Enum) else str(decision))
        self.calls_initiated = connection.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
        self.calls_connected = connection.execute(
            "SELECT COUNT(*) FROM calls WHERE current_state IN ('answered', 'connected', 'completed')"
        ).fetchone()[0]
        self.calls_failed = connection.execute(
            "SELECT COUNT(*) FROM calls WHERE current_state = 'failed'"
        ).fetchone()[0]

    @property
    def agent_utilization(self) -> float:
        if self.agent_seconds <= 0:
            return 0.0
        return min(1.0, self.connected_seconds / self.agent_seconds)

    def summary(self) -> dict[str, object]:
        return {
            "agent_utilization": round(self.agent_utilization, 2),
            "calls_initiated": self.calls_initiated,
            "calls_connected": self.calls_connected,
            "calls_failed": self.calls_failed,
            "pacing_recommendations": self.pacing_recommendations,
            "safety_decisions": self.safety_decisions,
        }
