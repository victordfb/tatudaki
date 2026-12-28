from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from cava.core.shared_kernel.money import Money


@dataclass(frozen=True, slots=True)
class PlanRecord:
    plan_id: UUID
    created_at: datetime
    is_complete: bool
    real_total: Money


@dataclass(frozen=True, slots=True)
class SavedListRef:
    shopping_list_id: UUID
    name: str


class SavedListPlans(Protocol):
    def plans_of(self, shopping_list_id: UUID) -> tuple[PlanRecord, ...]:
        """Every plan of the list, newest first."""
        ...


class SavedLists(Protocol):
    def saved_lists(self) -> tuple[SavedListRef, ...]:
        """The lists a schedule keeps re-optimizing, newest first."""
        ...
