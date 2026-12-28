from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class PurchaseListReport:
    """The latest plan of a list that was just marked "para comprar"; primitives only."""

    shopping_list_id: UUID
    shopping_list_name: str
    version: int
    deadline_met: bool | None
    is_complete: bool
    event: Literal["ready"] = "ready"


class PurchaseListAlerts(Protocol):
    def report(self, report: PurchaseListReport) -> None:
        """Raises its alerts; it may raise, and the caller guards it (BR-MON-13)."""
        ...
