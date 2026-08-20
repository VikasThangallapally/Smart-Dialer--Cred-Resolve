import sqlite3

from app.database.database import initialize_database
from app.events.event_handler import ProviderEventHandler
from app.providers.base_provider import BaseProvider, ProviderEvent
from app.providers.provider_a import ProviderA
from app.services.smart_dialer_service import CampaignMetrics, SmartDialerService


def seed_database(tmp_path, agents=2, borrowers=2):
    connection = sqlite3.connect(str(tmp_path / "service.db"))
    initialize_database(connection)
    connection.execute("INSERT INTO campaigns (id, name, status) VALUES ('campaign-1', 'Campaign', 'active')")
    connection.executemany(
        "INSERT INTO agents (id, name, current_state) VALUES (?, ?, 'available')",
        [(f"agent-{index}", f"Agent {index}") for index in range(agents)],
    )
    connection.executemany(
        "INSERT INTO borrowers (id, name, phone_number, campaign_id, status) VALUES (?, ?, ?, 'campaign-1', 'new')",
        [(f"borrower-{index}", f"Borrower {index}", f"+100{index}") for index in range(borrowers)],
    )
    connection.commit()
    return connection


def test_one_cycle_connects_campaign_to_events_and_states(tmp_path):
    connection = seed_database(tmp_path, agents=1, borrowers=1)
    provider = EventProvider()
    service = SmartDialerService(provider, connection)

    result = service.run_cycle(
        "campaign-1",
        CampaignMetrics(answer_rate=0.5, average_talk_time=90, call_setup_time=30),
    )

    assert result.safety is not None
    assert result.allocations[0].success is True
    assert [event.state for event in result.events] == [
        "ringing",
        "answered",
        "connected",
        "completed",
    ]
    assert connection.execute("SELECT current_state FROM calls").fetchone()[0] == "completed"
    assert connection.execute("SELECT current_state FROM agents").fetchone()[0] == "available"
    connection.close()


def test_safety_limits_number_of_allocations(tmp_path):
    connection = seed_database(tmp_path, agents=2, borrowers=3)
    service = SmartDialerService(ProviderA(), connection)

    result = service.run_cycle(
        "campaign-1",
        CampaignMetrics(answer_rate=0.5, average_talk_time=90, call_setup_time=30),
    )

    assert result.safety is not None
    assert len(result.allocations) == result.safety.recommended_calls
    assert len(result.allocations) <= result.safety.safe_capacity
    connection.close()


def test_unknown_campaign_does_not_allocate(tmp_path):
    connection = seed_database(tmp_path)
    result = SmartDialerService(ProviderA(), connection).run_cycle("missing")

    assert result.allocations == []
    assert result.message == "Campaign not found"
    assert connection.execute("SELECT COUNT(*) FROM calls").fetchone()[0] == 0
    connection.close()


class EventProvider(BaseProvider):
    name = "event_provider"

    def __init__(self):
        super().__init__()
        self.provider_call_id = None

    @property
    def is_healthy(self):
        return self._healthy

    def initiate_call(self, borrower_id, phone_number):
        self.provider_call_id = f"event-call-{borrower_id}"
        return self.provider_call_id

    def cancel_call(self, provider_call_id):
        return True

    def fetch_events(self):
        return [
            ProviderEvent("event-1", "RINGING", self.name, {"call_id": self.provider_call_id, "sequence": 2}),
            ProviderEvent("event-2", "ANSWERED", self.name, {"call_id": self.provider_call_id, "sequence": 3}),
            ProviderEvent("event-3", "CONNECTED", self.name, {"call_id": self.provider_call_id, "sequence": 4}),
            ProviderEvent("event-4", "COMPLETED", self.name, {"call_id": self.provider_call_id, "sequence": 5}),
        ]
