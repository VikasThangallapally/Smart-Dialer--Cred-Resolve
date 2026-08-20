from __future__ import annotations

import sqlite3
from pathlib import Path

from app.database.database import initialize_database
from app.providers.base_provider import BaseProvider, ProviderEvent
from app.services.smart_dialer_service import CampaignMetrics, SmartDialerService
from simulation.answer_rate_model import AnswerRateModel
from simulation.metrics import SimulationMetrics
from simulation.provider_conditions import ProviderConditions
from simulation.scenarios import SimulationScenario, default_scenarios


class SimulationProvider(BaseProvider):
    """Deterministic provider that records latency without waiting."""

    name = "simulation_provider"

    def __init__(self, answer_model: AnswerRateModel):
        super().__init__()
        self.answer_model = answer_model
        self.conditions = ProviderConditions()
        self.round_rate = answer_model.default_rate
        self.round_call_number = 0
        self.total_call_number = 0
        self.current_call_id: str | None = None
        self.current_call_answered = False

    @property
    def is_healthy(self) -> bool:
        return self._healthy and self.conditions.healthy

    def configure_round(self, conditions: ProviderConditions, answer_rate: float) -> None:
        self.conditions = conditions
        self.round_rate = answer_rate
        self.round_call_number = 0
        if conditions.healthy:
            self.reset_health()
        else:
            self._healthy = False

    def initiate_call(self, borrower_id: str, phone_number: str) -> str:
        self.round_call_number += 1
        self.total_call_number += 1
        if self.conditions.fails_call(self.round_call_number):
            raise TimeoutError(
                f"simulated provider timeout after {self.conditions.latency_seconds:.1f}s"
            )

        self.current_call_id = f"sim-call-{self.total_call_number}"
        self.current_call_answered = self.answer_model.answers_call(
            self.total_call_number,
            self.round_rate,
        )
        return self.current_call_id

    def cancel_call(self, provider_call_id: str) -> bool:
        return True

    def fetch_events(self) -> list[ProviderEvent]:
        if self.current_call_id is None:
            return []

        call_id = self.current_call_id
        events = [
            ProviderEvent(
                f"{call_id}-ringing",
                "RINGING",
                self.name,
                {"call_id": call_id, "sequence": 2},
            )
        ]
        if self.current_call_answered:
            events.extend(
                [
                    ProviderEvent(
                        f"{call_id}-answered",
                        "ANSWERED",
                        self.name,
                        {"call_id": call_id, "sequence": 3},
                    ),
                    ProviderEvent(
                        f"{call_id}-connected",
                        "CONNECTED",
                        self.name,
                        {"call_id": call_id, "sequence": 4},
                    ),
                    ProviderEvent(
                        f"{call_id}-completed",
                        "COMPLETED",
                        self.name,
                        {"call_id": call_id, "sequence": 5},
                    ),
                ]
            )
        else:
            events.append(
                ProviderEvent(
                    f"{call_id}-failed",
                    "FAILED",
                    self.name,
                    {"call_id": call_id, "sequence": 5},
                )
            )
        self.current_call_id = None
        return events


def _create_database(agent_count: int, borrower_count: int) -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    initialize_database(connection)
    connection.execute("INSERT INTO campaigns (id, name) VALUES ('simulation', 'Simulation Campaign')")
    connection.executemany(
        "INSERT INTO agents (id, name, current_state) VALUES (?, ?, 'available')",
        [(f"agent-{index}", f"Agent {index}") for index in range(agent_count)],
    )
    connection.executemany(
        """
        INSERT INTO borrowers (id, name, phone_number, campaign_id, status)
        VALUES (?, ?, ?, 'simulation', 'new')
        """,
        [(f"borrower-{index}", f"Borrower {index}", f"+100{index:04d}") for index in range(borrower_count)],
    )
    connection.commit()
    return connection


def _set_agent_availability(connection: sqlite3.Connection, available_count: int) -> None:
    rows = connection.execute("SELECT id FROM agents ORDER BY id").fetchall()
    for index, row in enumerate(rows):
        state = "available" if index < available_count else "offline"
        connection.execute(
            "UPDATE agents SET current_state = ?, current_call_id = NULL WHERE id = ?",
            (state, row["id"]),
        )
    connection.commit()


def run_scenario(scenario: SimulationScenario) -> dict[str, object]:
    connection = _create_database(max(scenario.agent_counts), 40)
    answer_model = AnswerRateModel(scenario.answer_rates[0])
    provider = SimulationProvider(answer_model)
    service = SmartDialerService(provider, connection)
    metrics = SimulationMetrics()
    simulated_seconds_per_round = 60.0

    for round_number in range(1, scenario.rounds + 1):
        answer_rate = scenario.value_for_round(scenario.answer_rates, round_number)
        talk_time = scenario.value_for_round(scenario.average_talk_times, round_number)
        conditions = scenario.provider_for_round(round_number)
        available_agents = scenario.agents_for_round(round_number)
        _set_agent_availability(connection, available_agents)
        provider.configure_round(conditions, answer_rate)

        result = service.run_cycle(
            "simulation",
            CampaignMetrics(
                answer_rate=answer_rate,
                average_talk_time=talk_time,
                call_setup_time=conditions.latency_seconds,
                recent_failure_rate=(
                    metrics.calls_failed / metrics.calls_initiated
                    if metrics.calls_initiated
                    else 0.0
                ),
            ),
        )
        metrics.record_cycle(
            connection,
            int(result.pacing_recommendation["recommended_calls"]),
            result.safety.decision if result.safety else "REJECT",
        )
        connected_this_round = sum(
            event.state in {"connected", "completed"}
            for event in result.events
        )
        metrics.agent_seconds += available_agents * simulated_seconds_per_round
        metrics.connected_seconds += connected_this_round * talk_time

    summary = metrics.summary()
    connection.close()
    return summary


def format_summary(scenario: SimulationScenario, summary: dict[str, object]) -> str:
    return "\n".join(
        [
            f"Scenario {scenario.name}",
            "-" * 60,
            f"Agent utilization:       {summary['agent_utilization']:.2f}",
            f"Calls initiated:         {summary['calls_initiated']}",
            f"Calls connected:         {summary['calls_connected']}",
            f"Calls failed:            {summary['calls_failed']}",
            f"Pacing recommendations:  {summary['pacing_recommendations']}",
            f"Safety decisions:        {summary['safety_decisions']}",
        ]
    )


def write_report(report: str) -> Path:
    output_path = Path(__file__).parents[1] / "results" / "simulation_report.txt"
    output_path.write_text(report + "\n", encoding="utf-8")
    return output_path


def main() -> None:
    sections = [
        format_summary(scenario, run_scenario(scenario))
        for scenario in default_scenarios()
    ]
    report = "\n\n".join(sections)
    print(f"\n{report}")
    print(f"\nSaved report to: {write_report(report)}")


if __name__ == "__main__":
    main()
