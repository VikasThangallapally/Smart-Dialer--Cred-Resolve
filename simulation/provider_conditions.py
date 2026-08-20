from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderConditions:
    """Deterministic provider behavior for a simulation round."""

    latency_seconds: float = 1.0
    failure_calls: frozenset[int] = frozenset()
    healthy: bool = True

    def fails_call(self, call_number: int) -> bool:
        return call_number in self.failure_calls or not self.healthy
