from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from app.database.database import get_connection, initialize_database
from app.database.transactions import (
    release_agent_reservation,
    release_borrower_reservation,
)
from app.dialer.call_allocator import AllocationResult, CallAllocator
from app.dialer.predictive_pacing import PacingInput, PredictivePacingEngine
from app.events.event_handler import EventHandleResult, ProviderEventHandler
from app.providers.base_provider import BaseProvider
from app.safety.safety_controller import SafetyController, SafetyDecision, SafetyResult


@dataclass(frozen=True)
class CampaignMetrics:
    answer_rate: float = 0.5
    average_talk_time: float = 90.0
    call_setup_time: float = 30.0
    recent_answer_rate: float | None = None
    recent_calls_started: int = 0
    recent_calls_answered: int = 0
    recent_failure_rate: float = 0.0
    previous_available_agents: int | None = None
    provider_healthy: bool = True


@dataclass
class DialingCycleResult:
    campaign_id: str
    pacing_recommendation: dict[str, float | int | str]
    safety: SafetyResult | None
    allocations: list[AllocationResult] = field(default_factory=list)
    events: list[EventHandleResult] = field(default_factory=list)
    message: str = ""


class SmartDialerService:
    """Run one explainable campaign dialing cycle."""

    def __init__(
        self,
        provider: BaseProvider,
        connection: sqlite3.Connection | None = None,
        pacing_engine: PredictivePacingEngine | None = None,
        safety_controller: SafetyController | None = None,
    ):
        self.connection = connection or initialize_database(get_connection())
        self.provider = provider
        self.pacing_engine = pacing_engine or PredictivePacingEngine()
        self.safety_controller = safety_controller or SafetyController()
        self.allocator = CallAllocator(self.connection)
        self.event_handler = ProviderEventHandler(self.connection)

    def run_cycle(
        self,
        campaign_id: str,
        metrics: CampaignMetrics | None = None,
    ) -> DialingCycleResult:
        metrics = metrics or CampaignMetrics()
        recommendation = self.pacing_engine.recommend(
            self._build_pacing_input(metrics)
        )
        result = DialingCycleResult(campaign_id, recommendation, None)

        campaign = self.connection.execute(
            "SELECT status FROM campaigns WHERE id = ?",
            (campaign_id,),
        ).fetchone()
        if campaign is None:
            result.message = "Campaign not found"
            return result
        campaign_status = campaign[0] if isinstance(campaign, tuple) else campaign["status"]
        if campaign_status != "active":
            result.message = "Campaign is inactive"
            return result

        result.safety = self.safety_controller.evaluate(
            int(recommendation["recommended_calls"]),
            self.connection,
            self.provider,
            recent_failures=round(metrics.recent_failure_rate * 100),
            recent_attempts=100 if metrics.recent_failure_rate else 0,
            previous_available_agents=metrics.previous_available_agents,
        )

        if result.safety.decision == SafetyDecision.REJECT:
            result.message = result.safety.reason
            return result

        calls_to_start = result.safety.recommended_calls
        if result.safety.decision == SafetyDecision.FALLBACK_TO_PROGRESSIVE:
            calls_to_start = min(1, calls_to_start)

        for _ in range(calls_to_start):
            allocation = self.allocator.allocate(self.provider.name, campaign_id)
            result.allocations.append(allocation)
            if not allocation.success:
                continue
            self._initiate_allocation(allocation, result)

        result.message = result.safety.reason
        return result

    def _initiate_allocation(
        self,
        allocation: AllocationResult,
        result: DialingCycleResult,
    ) -> None:
        try:
            call = self.connection.execute(
                "SELECT phone_number FROM borrowers WHERE id = ?",
                (allocation.borrower_id,),
            ).fetchone()
            if call is None:
                raise RuntimeError("Borrower disappeared during provider setup")

            phone_number = call[0] if isinstance(call, tuple) else call["phone_number"]
            provider_call_id = self.provider.initiate_call(allocation.borrower_id, phone_number)
            self.provider.record_success()
            self.connection.execute(
                """
                UPDATE calls
                SET provider_call_id = ?, current_state = 'initiated',
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (provider_call_id, allocation.call_id),
            )
            self.connection.commit()

            for event in self.provider.fetch_events():
                result.events.append(self.event_handler.handle(event))
        except (sqlite3.Error, RuntimeError, TimeoutError) as exc:
            self.provider.record_failure()
            self.connection.rollback()
            self.connection.execute(
                """
                UPDATE calls
                SET current_state = 'failed', ended_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (allocation.call_id,),
            )
            self.connection.commit()
            release_agent_reservation(allocation.agent_id, self.connection)
            release_borrower_reservation(allocation.borrower_id, self.connection)
            result.events.append(
                EventHandleResult(
                    processed=False,
                    state_changed=False,
                    call_id=allocation.call_id or "",
                    state="failed",
                    reason=str(exc),
                )
            )

    def _build_pacing_input(self, metrics: CampaignMetrics) -> PacingInput:
        counts = self._read_counts()
        return PacingInput(
            available_agents=counts["available_agents"],
            connected_calls=counts["connected_calls"],
            ringing_calls=counts["ringing_calls"],
            answer_rate=metrics.answer_rate,
            average_talk_time=metrics.average_talk_time,
            call_setup_time=metrics.call_setup_time,
            provider_healthy=self.provider.is_healthy and metrics.provider_healthy,
            recent_answer_rate=metrics.recent_answer_rate,
            recent_calls_started=metrics.recent_calls_started,
            recent_calls_answered=metrics.recent_calls_answered,
            recent_failure_rate=metrics.recent_failure_rate,
        )

    def _read_counts(self) -> dict[str, int]:
        def count(query: str) -> int:
            return int(self.connection.execute(query).fetchone()[0])

        return {
            "available_agents": count("SELECT COUNT(*) FROM agents WHERE current_state = 'available'"),
            "connected_calls": count(
                "SELECT COUNT(*) FROM calls WHERE current_state IN ('answered', 'connected')"
            ),
            "ringing_calls": count("SELECT COUNT(*) FROM calls WHERE current_state = 'ringing'"),
        }
