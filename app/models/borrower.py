from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class BorrowerStatus(str, Enum):
    """Basic borrower lifecycle state."""

    NEW = "new"
    CONTACTED = "contacted"
    ANSWERED = "answered"
    CALLBACK = "callback"
    COMPLETED = "completed"
    INVALID = "invalid"


@dataclass
class Borrower:
    """Represents a borrower in a campaign."""

    id: str
    name: str
    phone_number: str
    campaign_id: str
    status: BorrowerStatus = BorrowerStatus.NEW

    def update_status(self, status: BorrowerStatus) -> None:
        self.status = status
