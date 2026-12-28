import uuid
from datetime import date, datetime
from typing import Protocol

from cava.core.purchasing.domain.purchase import Purchase, PurchaseId
from cava.core.purchasing.domain.purchase_list import PurchaseList


class PurchaseRepository(Protocol):
    """Purchases are never changed or deleted; only their arrival is added (Q51 D8)."""

    def add_with_freeze(self, purchase: Purchase, frozen_list: PurchaseList) -> None:
        """Stores the purchase and the list's frozen time together, or neither (BR-BP-33)."""
        ...

    def get(self, purchase_id: PurchaseId) -> Purchase | None: ...

    def for_list(self, shopping_list_id: uuid.UUID) -> tuple[Purchase, ...]:
        """Oldest first: recorded at, then id."""
        ...

    def for_plan_order(self, plan_id: uuid.UUID, order_number: int) -> Purchase | None: ...

    def placed_between(self, since: datetime, until: datetime) -> tuple[Purchase, ...]:
        """The purchases of every list placed from `since` to `until`, both inclusive, oldest first."""
        ...

    def set_arrival(
        self, purchase_id: PurchaseId, arrived_on: date, business_days: int, by: str, at: datetime
    ) -> None: ...
