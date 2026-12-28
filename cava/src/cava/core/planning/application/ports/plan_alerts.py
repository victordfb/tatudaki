from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from cava.core.shared_kernel.money import Money


@dataclass(frozen=True, slots=True)
class PlanReport:
    """What an alert needs to know about the Current plan of a list; primitives and Money only."""

    shopping_list_id: UUID
    shopping_list_name: str
    version: int
    deadline_met: bool | None
    is_complete: bool
    event: Literal["ready", "new_version", "checked"]
    previous_version: int | None = None
    previous_real_total: Money | None = None
    real_total: Money | None = None
    reasons: tuple[str, ...] = ()


class PlanAlerts(Protocol):
    def report(self, report: PlanReport) -> None:
        """Never raises: an alert that cannot be raised is logged and the plan stays (BR-MON-13)."""
        ...
