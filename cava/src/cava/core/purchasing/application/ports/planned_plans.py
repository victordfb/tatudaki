import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from cava.core.purchasing.domain.planned_order import PlannedOrder


@dataclass(frozen=True, slots=True)
class PlannedPlan:
    """A buy plan as Purchasing sees it. The version is the plan's position among its list's plans, from 1 (Q51 D3)."""

    plan_id: uuid.UUID
    shopping_list_id: uuid.UUID
    version: int
    created_at: datetime
    orders: tuple[PlannedOrder, ...]
    deadline_met: bool | None = None  # None: no deadline, or nothing bought
    is_complete: bool = True  # False: some lines are unfulfillable

    def order(self, order_number: int) -> PlannedOrder | None:
        return next((order for order in self.orders if order.order_number == order_number), None)


@dataclass(frozen=True, slots=True)
class PlannedList:
    shopping_list_id: uuid.UUID
    name: str
    mode: str  # "purchase" or "quote"
    product_ids: tuple[str, ...]


class PlannedPlans(Protocol):
    def find(self, plan_id: uuid.UUID) -> PlannedPlan | None: ...

    def plans_of(self, shopping_list_id: uuid.UUID) -> tuple[PlannedPlan, ...]:
        """Oldest first, so the last one is the latest."""
        ...

    def list_info(self, shopping_list_id: uuid.UUID) -> PlannedList | None: ...
