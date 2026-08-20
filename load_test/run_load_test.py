from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from app.database.database import initialize_database
from app.dialer.call_allocator import CallAllocator
from app.providers.provider_a import ProviderA
from app.safety.safety_controller import SafetyController, SafetyLimits
from load_test.scenarios import DEFAULT_SCENARIOS, LoadScenario


@dataclass
class LoadTestResult:
    scenario: str
    agent_count: int
    processing_time_seconds: float
    calls_processed: int
    allocation_success_rate: float
    safety_decisions: dict[str, int]
    failed_operations: int
    throughput_calls_per_second: float
    bottleneck: str


def seed_database(agent_count: int) -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    initialize_database(connection)
    connection.execute("INSERT INTO campaigns (id, name) VALUES ('load-campaign', 'Load Test')")
    connection.executemany(
        "INSERT INTO agents (id, name, current_state) VALUES (?, ?, 'available')",
        ((f"agent-{index}", f"Agent {index}") for index in range(agent_count)),
    )
    connection.executemany(
        """
        INSERT INTO borrowers (id, name, phone_number, campaign_id, status)
        VALUES (?, ?, ?, 'load-campaign', 'new')
        """,
        (
            (f"borrower-{index}", f"Borrower {index}", f"+100{index:06d}")
            for index in range(agent_count)
        ),
    )
    connection.commit()
    return connection


def run_scenario(scenario: LoadScenario) -> LoadTestResult:
    setup_started = time.perf_counter()
    connection = seed_database(scenario.agent_count)
    setup_seconds = time.perf_counter() - setup_started

    safety = SafetyController(
        SafetyLimits(max_calls_per_decision=scenario.max_operations)
    )
    provider = ProviderA()
    allocator = CallAllocator(connection)
    decision_counts: dict[str, int] = {}
    operation_started = time.perf_counter()

    safety_result = safety.evaluate(
        scenario.max_operations,
        connection,
        provider,
    )
    decision_name = safety_result.decision.value
    decision_counts[decision_name] = 1
    approved_operations = safety_result.recommended_calls
    successful_allocations = 0
    failed_operations = 0

    for _ in range(approved_operations):
        allocation = allocator.allocate("load-test-provider", "load-campaign")
        if allocation.success:
            successful_allocations += 1
        else:
            failed_operations += 1

    operation_seconds = time.perf_counter() - operation_started
    processing_seconds = setup_seconds + operation_seconds
    calls_processed = approved_operations
    success_rate = successful_allocations / calls_processed if calls_processed else 0.0
    throughput = successful_allocations / operation_seconds if operation_seconds else 0.0

    if setup_seconds > operation_seconds * 2:
        bottleneck = "database seeding and initial table population"
    elif scenario.agent_count >= 10_000:
        bottleneck = "repeated agent/borrower scans and SQLite write transactions"
    else:
        bottleneck = "allocation queries and transaction overhead"

    connection.close()
    return LoadTestResult(
        scenario=scenario.name,
        agent_count=scenario.agent_count,
        processing_time_seconds=processing_seconds,
        calls_processed=calls_processed,
        allocation_success_rate=success_rate,
        safety_decisions=decision_counts,
        failed_operations=failed_operations,
        throughput_calls_per_second=throughput,
        bottleneck=bottleneck,
    )


def format_report(results: list[LoadTestResult]) -> str:
    lines = ["SmartDialer lightweight load-test report", "=" * 72]
    for result in results:
        lines.extend(
            [
                f"\n{result.scenario}",
                f"  Processing time:        {result.processing_time_seconds:.3f}s",
                f"  Calls processed:        {result.calls_processed}",
                f"  Allocation success:     {result.allocation_success_rate:.1%}",
                f"  Safety decisions:       {result.safety_decisions}",
                f"  Failed operations:      {result.failed_operations}",
                f"  Approx. throughput:     {result.throughput_calls_per_second:.1f} calls/s",
                f"  Likely bottleneck:      {result.bottleneck}",
            ]
        )

    lines.extend(
        [
            "\nBottleneck summary",
            "-" * 72,
            "At 100 agents the prototype is dominated by normal transaction overhead. "
            "At 1,000 agents, repeated selection scans become more visible. At 10,000 "
            "agents, SQLite scans, sorting, and per-allocation write transactions are "
            "the likely bottlenecks. A production system would add indexes and batch "
            "or queue work, but those optimizations are intentionally outside this test.",
        ]
    )
    return "\n".join(lines)


def write_report(report: str) -> Path:
    output_path = Path(__file__).parents[1] / "results" / "load_test_report.txt"
    output_path.write_text(report + "\n", encoding="utf-8")
    return output_path


def main() -> None:
    results = [run_scenario(scenario) for scenario in DEFAULT_SCENARIOS]
    report = format_report(results)
    print(report)
    print(f"\nSaved report to: {write_report(report)}")


if __name__ == "__main__":
    main()
