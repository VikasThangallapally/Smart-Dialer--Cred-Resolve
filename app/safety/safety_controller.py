from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from enum import Enum
from typing import Any


class SafetyDecision(str, Enum):
    APPROVE = "APPROVE"
    REDUCE = "REDUCE"
    REJECT = "REJECT"
    FALLBACK_TO_PROGRESSIVE = "FALLBACK_TO_PROGRESSIVE"


@dataclass(frozen=True)
class SafetyLimits:
    max_calls_per_decision: int = 10
    max_failure_rate: float = 0.50
    sudden_drop_threshold: int = 2


@dataclass(frozen=True)
class SafetyResult:
    decision: SafetyDecision
    recommended_calls: int
    safe_capacity: int
    reason: str
    available_agents: int
    reserved_agents: int
    dialing_calls: int
    connected_calls: int
    ringing_calls: int


class SafetyController:
    """Independent safety boundary between pacing recommendations and allocation."""

    def __init__(self, limits: SafetyLimits | None = None):
        self.limits = limits or SafetyLimits()

    def evaluate(
        self,
        requested_calls: int,
        connection: sqlite3.Connection,
        provider: Any,
        *,
        recent_failures: int = 0,
        recent_attempts: int = 0,
        previous_available_agents: int | None = None,
    ) -> SafetyResult:
        counts = self._read_counts(connection)
        active_calls_on_available_agents = connection.execute(
            """
            SELECT COUNT(*)
            FROM calls
            JOIN agents ON agents.id = calls.agent_id
            WHERE agents.current_state = 'available'
              AND calls.current_state IN ('initiated', 'ringing', 'answered', 'connected')
            """
        ).fetchone()[0]
        safe_capacity = max(
            0,
            min(
                counts["available_agents"]
                - active_calls_on_available_agents,
                self.limits.max_calls_per_decision,
            ),
        )
        requested_calls = max(0, requested_calls)

        if not self._provider_is_healthy(provider):
            return self._result(SafetyDecision.REJECT, 0, safe_capacity, counts, "Provider is unhealthy")

        if counts["available_agents"] == 0:
            return self._result(SafetyDecision.REJECT, 0, 0, counts, "No available agent")

        if previous_available_agents is not None and (
            previous_available_agents - counts["available_agents"] >= self.limits.sudden_drop_threshold
        ):
            return self._result(
                SafetyDecision.FALLBACK_TO_PROGRESSIVE,
                min(1, safe_capacity),
                safe_capacity,
                counts,
                "Agent availability dropped suddenly",
            )

        failure_rate = recent_failures / recent_attempts if recent_attempts > 0 else 0.0
        if failure_rate > self.limits.max_failure_rate:
            return self._result(
                SafetyDecision.FALLBACK_TO_PROGRESSIVE,
                min(1, safe_capacity),
                safe_capacity,
                counts,
                f"Recent failure rate is too high ({failure_rate:.2f})",
            )

        if safe_capacity == 0:
            return self._result(
                SafetyDecision.REJECT,
                0,
                0,
                counts,
                "No safe call capacity remains",
            )

        if requested_calls <= safe_capacity:
            return self._result(
                SafetyDecision.APPROVE,
                requested_calls,
                safe_capacity,
                counts,
                "Requested calls are within independently calculated safe capacity",
            )

        return self._result(
            SafetyDecision.REDUCE,
            safe_capacity,
            safe_capacity,
            counts,
            f"Requested {requested_calls} calls exceeds safe capacity of {safe_capacity}",
        )

    def can_start_call(self, connection: sqlite3.Connection, agent_id: str, borrower_id: str) -> bool:
        """Per-call gate retained for the allocator and progressive dialer."""
        agent = connection.execute(
            "SELECT current_state FROM agents WHERE id = ?",
            (agent_id,),
        ).fetchone()
        borrower = connection.execute(
            "SELECT status FROM borrowers WHERE id = ?",
            (borrower_id,),
        ).fetchone()
        if agent is None or borrower is None:
            return False

        agent_state = agent[0] if isinstance(agent, tuple) else agent["current_state"]
        borrower_status = borrower[0] if isinstance(borrower, tuple) else borrower["status"]
        return agent_state == "reserved" and borrower_status == "reserved"

    @staticmethod
    def _provider_is_healthy(provider: Any) -> bool:
        return bool(provider.is_healthy if hasattr(provider, "is_healthy") else provider)

    @staticmethod
    def _read_counts(connection: sqlite3.Connection) -> dict[str, int]:
        def count(query: str) -> int:
            return int(connection.execute(query).fetchone()[0])

        return {
            "available_agents": count("SELECT COUNT(*) FROM agents WHERE current_state = 'available'"),
            "reserved_agents": count("SELECT COUNT(*) FROM agents WHERE current_state = 'reserved'"),
            "dialing_calls": count("SELECT COUNT(*) FROM calls WHERE current_state = 'initiated'"),
            "connected_calls": count(
                "SELECT COUNT(*) FROM calls WHERE current_state IN ('answered', 'connected')"
            ),
            "ringing_calls": count("SELECT COUNT(*) FROM calls WHERE current_state = 'ringing'"),
        }

    @staticmethod
    def _result(
        decision: SafetyDecision,
        recommended_calls: int,
        safe_capacity: int,
        counts: dict[str, int],
        reason: str,
    ) -> SafetyResult:
        return SafetyResult(
            decision=decision,
            recommended_calls=recommended_calls,
            safe_capacity=safe_capacity,
            reason=reason,
            **counts,
        )
