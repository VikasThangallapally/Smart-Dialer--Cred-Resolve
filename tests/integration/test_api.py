import sqlite3

from fastapi.testclient import TestClient

from app.database.database import initialize_database
from app.main import create_app
from app.providers.provider_a import ProviderA


def make_client():
    connection = sqlite3.connect(":memory:", check_same_thread=False)
    connection.row_factory = sqlite3.Row
    initialize_database(connection)
    connection.execute("INSERT INTO campaigns (id, name) VALUES ('campaign-1', 'Existing Campaign')")
    connection.execute("INSERT INTO agents (id, name, current_state) VALUES ('agent-1', 'Agent One', 'available')")
    connection.execute(
        "INSERT INTO borrowers (id, name, phone_number, campaign_id, status) VALUES ('borrower-1', 'Borrower One', '+100', 'campaign-1', 'new')"
    )
    connection.commit()
    return TestClient(create_app(connection, ProviderA())), connection


def test_health_and_read_endpoints():
    client, connection = make_client()

    root = client.get("/")
    assert root.status_code == 200
    assert root.json()["status"] == "running"
    assert client.get("/health").json()["status"] == "healthy"
    assert len(client.get("/agents").json()) == 1
    assert client.get("/calls").json() == []
    assert client.get("/metrics").json()["available_agents"] == 1
    connection.close()


def test_campaign_creation_and_start():
    client, connection = make_client()

    response = client.post("/campaigns", json={"campaign_id": "campaign-2", "name": "New Campaign"})
    assert response.status_code == 200
    assert response.json() == {"id": "campaign-2", "name": "New Campaign", "status": "active"}

    start = client.post("/campaigns/campaign-2/start")
    assert start.status_code == 200
    assert start.json()["status"] == "active"
    connection.close()


def test_progressive_endpoint_delegates_to_dialer(tmp_path):
    client, connection = make_client()

    response = client.post("/dial/progressive", json={})

    assert response.status_code == 200
    assert response.json()["success"] is True
    assert len(client.get("/calls").json()) == 1
    connection.close()


def test_predictive_endpoint_returns_orchestration_result():
    client, connection = make_client()

    response = client.post(
        "/dial/predictive",
        json={"campaign_id": "campaign-1", "answer_rate": 0.5},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["pacing_recommendation"]["recommended_calls"] >= 0
    assert body["safety"]["decision"] == "APPROVE"
    connection.close()


def test_provider_event_endpoint_delegates_to_handler():
    client, connection = make_client()
    progressive = client.post("/dial/progressive", json={}).json()
    call_id = progressive["call_id"]

    response = client.post(
        "/providers/events",
        json={
            "event_id": "api-event-1",
            "event_type": "RINGING",
            "payload": {"call_id": call_id, "sequence": 2},
        },
    )

    assert response.status_code == 200
    assert response.json()["state"] == "ringing"
    connection.close()
