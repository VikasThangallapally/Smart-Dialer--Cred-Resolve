from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from app.models.borrower import Borrower


class CampaignStatus(str, Enum):
    """Whether a campaign is active or not."""

    ACTIVE = "active"
    INACTIVE = "inactive"


@dataclass
class Campaign:
    """Groups borrowers into a dialer campaign."""

    id: str
    name: str
    borrowers: list[Borrower] = field(default_factory=list)
    status: CampaignStatus = CampaignStatus.ACTIVE

    def add_borrower(self, borrower: Borrower) -> None:
        self.borrowers.append(borrower)

    def activate(self) -> None:
        self.status = CampaignStatus.ACTIVE

    def deactivate(self) -> None:
        self.status = CampaignStatus.INACTIVE
