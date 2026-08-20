from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from app.services.smart_dialer_service import CampaignMetrics


class DatasetMetricsLoader:
    """Build pacing metrics from the provided CSV exports."""

    def __init__(
        self,
        calls_path: str | Path,
        attempts_path: str | Path,
        vendors_path: str | Path,
    ):
        self.calls_path = Path(calls_path)
        self.attempts_path = Path(attempts_path)
        self.vendors_path = Path(vendors_path)

    def load(self, campaign_id: str | None = None) -> CampaignMetrics:
        calls = self._read_rows(self.calls_path)
        if campaign_id is not None:
            calls = [row for row in calls if row.get("campaign_id") == campaign_id]

        attempts = self._read_rows(self.attempts_path)
        vendors = self._read_rows(self.vendors_path)
        answer_rate = self._answer_rate(calls)
        recent_calls = self._recent_rows(calls, limit=20)

        return CampaignMetrics(
            answer_rate=answer_rate,
            average_talk_time=self._average_talk_time(calls),
            call_setup_time=30.0,
            provider_healthy=any(row.get("status") == "ACTIVE" for row in vendors),
            recent_answer_rate=self._answer_rate(recent_calls),
            recent_calls_started=len(recent_calls),
            recent_calls_answered=sum(
                row.get("call_status") == "ANSWERED" for row in recent_calls
            ),
            recent_failure_rate=self._failure_rate(attempts),
            previous_available_agents=None,
        )

    @staticmethod
    def _read_rows(path: Path) -> list[dict[str, str]]:
        with path.open(newline="", encoding="utf-8-sig") as file:
            return list(csv.DictReader(file))

    @staticmethod
    def _answer_rate(calls: list[dict[str, str]]) -> float:
        if not calls:
            return 0.0
        answered = sum(row.get("call_status") == "ANSWERED" for row in calls)
        return answered / len(calls)

    @staticmethod
    def _average_talk_time(calls: list[dict[str, str]]) -> float:
        answered_durations = [
            float(row["duration_sec"])
            for row in calls
            if row.get("call_status") == "ANSWERED" and row.get("duration_sec")
        ]
        if not answered_durations:
            return 0.0
        return sum(answered_durations) / len(answered_durations)

    @staticmethod
    def _failure_rate(attempts: list[dict[str, str]]) -> float:
        if not attempts:
            return 0.0
        failures = sum(row.get("attempt_status") == "FAILED" for row in attempts)
        return failures / len(attempts)

    @staticmethod
    def _recent_rows(rows: list[dict[str, str]], limit: int) -> list[dict[str, str]]:
        return sorted(
            rows,
            key=lambda row: DatasetMetricsLoader._parse_timestamp(row.get("event_at", "")),
            reverse=True,
        )[:limit]

    @staticmethod
    def _parse_timestamp(value: str) -> datetime:
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return datetime.min
