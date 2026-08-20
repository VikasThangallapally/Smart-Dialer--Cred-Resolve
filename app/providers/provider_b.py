from __future__ import annotations

from app.providers.base_provider import BaseProvider, ProviderEvent


class ProviderB(BaseProvider):
    """Mock provider with flaky behavior to exercise defensive handling."""

    name = "provider_b"

    def __init__(self, fail_on_call: bool = False, duplicate_event: bool = True, out_of_order: bool = True):
        super().__init__()
        self.fail_on_call = fail_on_call
        self.duplicate_event = duplicate_event
        self.out_of_order = out_of_order
        self._event_index = 0

    @property
    def is_healthy(self) -> bool:
        return self._healthy and not self.fail_on_call

    def initiate_call(self, borrower_id: str, phone_number: str) -> str:
        if self.fail_on_call:
            raise TimeoutError("Provider B timed out while initiating call")
        return f"provider_b_call_{borrower_id}_{phone_number.replace('+', '')}"

    def cancel_call(self, provider_call_id: str) -> bool:
        return True

    def fetch_events(self) -> list[ProviderEvent]:
        events: list[ProviderEvent] = []

        if self.out_of_order and self._event_index == 0:
            events.append(
                ProviderEvent(
                    event_id="provider_b_event_2",
                    event_type="ringing",
                    provider_name=self.name,
                    payload={"call_id": "provider_b_call_001", "sequence": 2},
                )
            )
            self._event_index += 1
            return events

        if self.duplicate_event and self._event_index == 1:
            events.append(
                ProviderEvent(
                    event_id="provider_b_event_1",
                    event_type="initiated",
                    provider_name=self.name,
                    payload={"call_id": "provider_b_call_001", "sequence": 1},
                )
            )
            self._event_index += 1
            return events

        if self._event_index == 2:
            events.append(
                ProviderEvent(
                    event_id="provider_b_event_1",
                    event_type="initiated",
                    provider_name=self.name,
                    payload={"call_id": "provider_b_call_001", "sequence": 1},
                )
            )
            self._event_index += 1
            return events

        events.append(
            ProviderEvent(
                event_id="provider_b_event_1",
                event_type="initiated",
                provider_name=self.name,
                payload={"call_id": "provider_b_call_001", "sequence": 1},
            )
        )
        self._event_index += 1
        return events
