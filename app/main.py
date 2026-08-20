from __future__ import annotations

import sqlite3
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from app.database.database import get_connection, initialize_database
from app.dialer.progressive_dialer import ProgressiveDialer
from app.events.event_handler import ProviderEventHandler
from app.providers.base_provider import BaseProvider, ProviderEvent
from app.providers.provider_a import ProviderA
from app.services.smart_dialer_service import CampaignMetrics, SmartDialerService


class CampaignCreateRequest(BaseModel):
    name: str = Field(min_length=1)
    campaign_id: str | None = None


class CampaignResponse(BaseModel):
    id: str
    name: str
    status: str


class DialRequest(BaseModel):
    campaign_id: str | None = None
    answer_rate: float = 0.5
    average_talk_time: float = 90.0
    call_setup_time: float = 30.0
    recent_failure_rate: float = 0.0


class ProviderEventRequest(BaseModel):
    event_id: str
    event_type: str
    provider_name: str = "provider_a"
    payload: dict[str, Any]


class DecisionResponse(BaseModel):
    message: str
    allocations: list[dict[str, Any]] = Field(default_factory=list)
    events: list[dict[str, Any]] = Field(default_factory=list)
    safety: dict[str, Any] | None = None
    pacing_recommendation: dict[str, Any] | None = None


def _serialize(value: Any) -> Any:
    if hasattr(value, "value"):
        return value.value
    if hasattr(value, "__dataclass_fields__"):
        return {key: _serialize(getattr(value, key)) for key in value.__dataclass_fields__}
    if isinstance(value, list):
        return [_serialize(item) for item in value]
    if isinstance(value, dict):
        return {key: _serialize(item) for key, item in value.items()}
    return value


def create_app(
    connection: sqlite3.Connection | None = None,
    provider: BaseProvider | None = None,
) -> FastAPI:
    app_connection = connection or initialize_database(get_connection())
    app_provider = provider or ProviderA()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        initialize_database(app_connection)
        yield
        if connection is None:
            app_connection.close()

    app = FastAPI(title="SmartDialer API", version="0.1.0", lifespan=lifespan)

    @app.get("/")
    def root():
        return {
            "service": "SmartDialer API",
            "status": "running",
            "docs": "/docs",
            "health": "/health",
        }

    @app.post("/campaigns", response_model=CampaignResponse)
    def create_campaign(request: CampaignCreateRequest):
        campaign_id = request.campaign_id or str(uuid4())
        app_connection.execute(
            "INSERT INTO campaigns (id, name, status) VALUES (?, ?, 'active')",
            (campaign_id, request.name),
        )
        app_connection.commit()
        return CampaignResponse(id=campaign_id, name=request.name, status="active")

    @app.post("/campaigns/{campaign_id}/start")
    def start_campaign(campaign_id: str):
        row = app_connection.execute(
            "SELECT id, name, status FROM campaigns WHERE id = ?",
            (campaign_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Campaign not found")
        app_connection.execute(
            "UPDATE campaigns SET status = 'active', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (campaign_id,),
        )
        app_connection.commit()
        return {"campaign_id": campaign_id, "status": "active"}

    @app.post("/dial/progressive")
    def progressive_dial(request: DialRequest):
        result = ProgressiveDialer(app_provider, app_connection).dial_next()
        return _serialize(result)

    @app.post("/dial/predictive", response_model=DecisionResponse)
    def predictive_dial(request: DialRequest):
        campaign_id = request.campaign_id
        if not campaign_id:
            raise HTTPException(status_code=400, detail="campaign_id is required")
        result = SmartDialerService(app_provider, app_connection).run_cycle(
            campaign_id,
            CampaignMetrics(
                answer_rate=request.answer_rate,
                average_talk_time=request.average_talk_time,
                call_setup_time=request.call_setup_time,
                recent_failure_rate=request.recent_failure_rate,
            ),
        )
        return _serialize(result)

    @app.post("/providers/events")
    def provider_event(request: ProviderEventRequest):
        result = ProviderEventHandler(app_connection).handle(
            ProviderEvent(
                event_id=request.event_id,
                event_type=request.event_type,
                provider_name=request.provider_name,
                payload=request.payload,
            )
        )
        return _serialize(result)

    @app.get("/agents")
    def list_agents():
        rows = app_connection.execute(
            "SELECT id, name, current_state, current_call_id, updated_at FROM agents ORDER BY name"
        ).fetchall()
        return [dict(row) for row in rows]

    @app.get("/calls")
    def list_calls():
        rows = app_connection.execute(
            "SELECT id, agent_id, borrower_id, provider_name, current_state, provider_call_id, updated_at "
            "FROM calls ORDER BY created_at DESC"
        ).fetchall()
        return [dict(row) for row in rows]

    @app.get("/metrics")
    def metrics():
        return {
            "agents": app_connection.execute("SELECT COUNT(*) FROM agents").fetchone()[0],
            "available_agents": app_connection.execute(
                "SELECT COUNT(*) FROM agents WHERE current_state = 'available'"
            ).fetchone()[0],
            "calls": app_connection.execute("SELECT COUNT(*) FROM calls").fetchone()[0],
            "active_calls": app_connection.execute(
                "SELECT COUNT(*) FROM calls WHERE current_state IN ('initiated', 'ringing', 'answered', 'connected')"
            ).fetchone()[0],
        }

    @app.get("/health")
    def health():
        app_connection.execute("SELECT 1").fetchone()
        return {"status": "healthy", "provider": app_provider.name, "provider_healthy": app_provider.is_healthy}

    return app


app = create_app()
