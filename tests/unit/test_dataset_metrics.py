import csv
from pathlib import Path

from app.services.dataset_metrics import DatasetMetricsLoader


def write_csv(path, fieldnames, rows):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def test_loader_builds_campaign_metrics(tmp_path):
    calls_path = tmp_path / "calls.csv"
    attempts_path = tmp_path / "attempts.csv"
    vendors_path = tmp_path / "vendors.csv"

    write_csv(
        calls_path,
        ["call_id", "campaign_id", "event_at", "call_status", "duration_sec"],
        [
            {"call_id": "1", "campaign_id": "campaign-1", "event_at": "2026-01-01 10:00:00", "call_status": "ANSWERED", "duration_sec": "120"},
            {"call_id": "2", "campaign_id": "campaign-1", "event_at": "2026-01-02 10:00:00", "call_status": "FAILED", "duration_sec": "5"},
            {"call_id": "3", "campaign_id": "campaign-2", "event_at": "2026-01-03 10:00:00", "call_status": "ANSWERED", "duration_sec": "60"},
        ],
    )
    write_csv(
        attempts_path,
        ["attempt_id", "attempt_status"],
        [
            {"attempt_id": "1", "attempt_status": "FAILED"},
            {"attempt_id": "2", "attempt_status": "CONNECTED"},
        ],
    )
    write_csv(
        vendors_path,
        ["vendor_id", "status"],
        [{"vendor_id": "vendor-1", "status": "ACTIVE"}],
    )

    metrics = DatasetMetricsLoader(calls_path, attempts_path, vendors_path).load("campaign-1")

    assert metrics.answer_rate == 0.5
    assert metrics.average_talk_time == 120
    assert metrics.recent_answer_rate == 0.5
    assert metrics.recent_calls_started == 2
    assert metrics.recent_calls_answered == 1
    assert metrics.recent_failure_rate == 0.5
    assert metrics.provider_healthy is True


def test_loader_reads_provided_dataset():
    data_path = Path(__file__).parents[2] / "Data sets"

    metrics = DatasetMetricsLoader(
        data_path / "calls.csv",
        data_path / "call_attempts.csv",
        data_path / "vendor_telephony.csv",
    ).load()

    assert 0 < metrics.answer_rate < 1
    assert metrics.average_talk_time > 0
    assert 0 < metrics.recent_failure_rate < 1
    assert metrics.provider_healthy is True
