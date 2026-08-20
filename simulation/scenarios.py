from __future__ import annotations

from dataclasses import dataclass

from simulation.provider_conditions import ProviderConditions


@dataclass(frozen=True)
class SimulationScenario:
    name: str
    answer_rates: list[float]
    average_talk_times: list[float]
    agent_counts: list[int]
    provider_conditions: list[ProviderConditions]
    rounds: int = 4

    def value_for_round(self, values: list[float], round_number: int) -> float:
        return values[min(round_number - 1, len(values) - 1)]

    def agents_for_round(self, round_number: int) -> int:
        return self.agent_counts[min(round_number - 1, len(self.agent_counts) - 1)]

    def provider_for_round(self, round_number: int) -> ProviderConditions:
        return self.provider_conditions[
            min(round_number - 1, len(self.provider_conditions) - 1)
        ]


def default_scenarios() -> list[SimulationScenario]:
    healthy = [ProviderConditions(latency_seconds=1.0) for _ in range(4)]
    return [
        SimulationScenario("A - low answer rate", [0.20], [120], [5], healthy),
        SimulationScenario("B - balanced campaign", [0.50], [90], [5], healthy),
        SimulationScenario("C - high answer rate, long talk", [0.70], [180], [5], healthy),
        SimulationScenario(
            "D - changing conditions",
            [0.20, 0.50, 0.70, 0.30],
            [120, 90, 180, 60],
            [5, 4, 2, 5],
            [
                ProviderConditions(latency_seconds=1.0),
                ProviderConditions(latency_seconds=2.0, failure_calls=frozenset({2})),
                ProviderConditions(latency_seconds=1.0, healthy=False),
                ProviderConditions(latency_seconds=0.5),
            ],
        ),
    ]
