from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass
class ProviderEvent:
    """Simple provider event payload used by the dialer."""

    event_id: str
    event_type: str
    provider_name: str
    payload: dict[str, Any]


@dataclass(frozen=True)
class RetryPolicy:
    """Bound provider attempts; one attempt is the safe default."""

    max_attempts: int = 1

    def can_attempt(self, attempts: int) -> bool:
        return attempts < max(1, self.max_attempts)


class BaseProvider(ABC):
    """Minimum interface for a telecom provider mock."""

    name: str

    def __init__(self, failure_threshold: int = 1):
        self.failure_threshold = max(1, failure_threshold)
        self._consecutive_failures = 0
        self._healthy = True

    @property
    @abstractmethod
    def is_healthy(self) -> bool:
        """Return whether the provider is healthy and usable."""

    @abstractmethod
    def initiate_call(self, borrower_id: str, phone_number: str) -> str:
        """Return a provider-specific call identifier."""

    @abstractmethod
    def cancel_call(self, provider_call_id: str) -> bool:
        """Cancel a call if supported by the provider."""

    @abstractmethod
    def fetch_events(self) -> list[ProviderEvent]:
        """Return provider events for processing."""

    @property
    def consecutive_failures(self) -> int:
        return getattr(self, "_consecutive_failures", 0)

    def record_failure(self) -> None:
        self._consecutive_failures = self.consecutive_failures + 1
        if self._consecutive_failures >= getattr(self, "failure_threshold", 1):
            self._healthy = False

    def record_success(self) -> None:
        self._consecutive_failures = 0
        self._healthy = True

    def reset_health(self) -> None:
        """Explicitly mark a recovered provider healthy again."""
        self.record_success()
