from __future__ import annotations

from app.providers.base_provider import BaseProvider, ProviderEvent


class ProviderA(BaseProvider):
    """Deterministic, reliable provider used for normal happy-path dialing."""

    name = "provider_a"

    def __init__(self):
        super().__init__()

    @property
    def is_healthy(self) -> bool:
        return self._healthy

    def initiate_call(self, borrower_id: str, phone_number: str) -> str:
        return f"provider_a_call_{borrower_id}_{phone_number.replace('+', '')}"

    def cancel_call(self, provider_call_id: str) -> bool:
        return True

    def fetch_events(self) -> list[ProviderEvent]:
        return []
