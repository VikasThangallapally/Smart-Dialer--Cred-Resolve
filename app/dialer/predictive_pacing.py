from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PacingInput:
    available_agents: int
    connected_calls: int
    ringing_calls: int
    answer_rate: float
    average_talk_time: float
    call_setup_time: float
    provider_healthy: bool = True
    recent_answer_rate: float | None = None
    recent_calls_started: int = 0
    recent_calls_answered: int = 0
    recent_failure_rate: float = 0.0


class PredictivePacingEngine:
    """Recommend additional calls using a small, explainable pacing formula."""

    def recommend(self, pacing_input: PacingInput) -> dict[str, float | int | str]:
        answer_rate, answer_rate_reason = self._effective_answer_rate(pacing_input)
        average_talk_time = max(0.0, pacing_input.average_talk_time)
        setup_time = max(0.0, pacing_input.call_setup_time)

        if pacing_input.available_agents <= 0:
            return self._result(0, answer_rate, average_talk_time, "No available agents")

        if not pacing_input.provider_healthy:
            return self._result(0, answer_rate, average_talk_time, "Provider is unhealthy")

        active_calls = max(0, pacing_input.connected_calls) + max(0, pacing_input.ringing_calls)
        capacity = pacing_input.available_agents - active_calls
        if capacity <= 0:
            return self._result(0, answer_rate, average_talk_time, "All available agent capacity is in use")

        # One call per free agent is the baseline. A lower answer rate and a
        # shorter talk time justify a small, bounded pre-dialing bonus.
        pacing_bonus = capacity * (1.0 - answer_rate) * setup_time / (
            average_talk_time + setup_time
        )
        recommendation = max(0, round(capacity + pacing_bonus))
        failure_rate = min(1.0, max(0.0, pacing_input.recent_failure_rate))
        if failure_rate > 0:
            recommendation = max(0, round(recommendation * (1.0 - failure_rate)))

        reasons = [
            f"{capacity} agent slots remain after {active_calls} active calls",
            f"answer rate is {answer_rate:.2f}",
            f"average talk time is {average_talk_time:.0f}s",
            f"call setup time is {setup_time:.0f}s",
        ]
        if answer_rate_reason:
            reasons.append(answer_rate_reason)
        if pacing_input.recent_calls_started or pacing_input.recent_calls_answered:
            reasons.append(
                f"recent campaign behavior: {pacing_input.recent_calls_answered} answers from "
                f"{pacing_input.recent_calls_started} calls"
            )
        if failure_rate > 0:
            reasons.append(f"recent provider failure rate is {failure_rate:.2f}")

        return self._result(recommendation, answer_rate, average_talk_time, "; ".join(reasons))

    def _effective_answer_rate(self, pacing_input: PacingInput) -> tuple[float, str]:
        if pacing_input.recent_answer_rate is not None:
            return self._clamp_rate(pacing_input.recent_answer_rate), "recent campaign answer rate was used"

        if pacing_input.recent_calls_started > 0:
            recent_rate = self._clamp_rate(
                pacing_input.recent_calls_answered / pacing_input.recent_calls_started
            )
            historical_rate = self._clamp_rate(pacing_input.answer_rate)
            smoothed_rate = (historical_rate + recent_rate) / 2
            return smoothed_rate, (
                f"smoothed historical rate {historical_rate:.2f} with recent rate {recent_rate:.2f}"
            )

        return self._clamp_rate(pacing_input.answer_rate), "historical answer rate was used"

    @staticmethod
    def _clamp_rate(answer_rate: float) -> float:
        return min(1.0, max(0.0, answer_rate))

    @staticmethod
    def _result(
        recommended_calls: int,
        answer_rate: float,
        average_talk_time: float,
        reason: str,
    ) -> dict[str, float | int | str]:
        return {
            "recommended_calls": recommended_calls,
            "answer_rate": answer_rate,
            "average_talk_time": average_talk_time,
            "reason": reason,
        }
