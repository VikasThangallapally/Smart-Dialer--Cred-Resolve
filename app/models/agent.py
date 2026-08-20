from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.models.call import Call


class AgentState(str, Enum):
    """Lifecycle states for a dialer agent."""

    IDLE = "idle"
    AVAILABLE = "available"
    DIALING = "dialing"
    TALKING = "talking"
    WRAP_UP = "wrap_up"
    OFFLINE = "offline"


@dataclass
class Agent:
    """Represents a human or virtual dialer agent."""

    id: str
    name: str
    current_state: AgentState = AgentState.IDLE
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)
    current_call: Call | None = None

    def mark_state(self, state: AgentState) -> None:
        self.current_state = state
        self.updated_at = datetime.utcnow()
