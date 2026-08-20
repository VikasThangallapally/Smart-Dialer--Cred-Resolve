from __future__ import annotations


class AnswerRateModel:
    """Deterministically answer every Nth call based on the configured rate."""

    def __init__(self, default_rate: float):
        self.default_rate = min(1.0, max(0.0, default_rate))

    def rate_for_round(self, round_number: int, rates: list[float] | None = None) -> float:
        if rates:
            rate = rates[min(round_number - 1, len(rates) - 1)]
        else:
            rate = self.default_rate
        return min(1.0, max(0.0, rate))

    def answers_call(self, call_number: int, rate: float) -> bool:
        if rate <= 0:
            return False
        if rate >= 1:
            return True
        window_position = (call_number - 1) % 10
        return window_position < round(rate * 10)
