from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app


def test_default_app_health_works_across_fastapi_lifespan(tmp_path, monkeypatch):
    monkeypatch.setenv("SMART_DIALER_DB_PATH", str(Path(tmp_path) / "default.db"))

    with TestClient(create_app()) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"
