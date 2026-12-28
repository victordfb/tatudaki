from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal, Never
from uuid import UUID

from cava.core.shared_kernel.messaging import Query
from cava.core.shared_kernel.money import Money


@dataclass(frozen=True, slots=True)
class PurchaseListView:
    shopping_list_id: UUID
    name: str
    status: Literal["to_buy", "dismissed"]
    origin: str
    marked_at: datetime
    frozen: bool
    automatically_replannable: bool  # to buy and not frozen
    plan_version: int | None  # of the latest plan
    recorded_orders: int
    total_orders: int
    planned_total: Money  # over the recorded purchases
    amount_paid: Money
    deviation_amount: Money
    deviation_percent: Decimal | None
    product_ids: tuple[str, ...]
    dismissal_reason: str | None = None


@dataclass(frozen=True, slots=True)
class ListPurchaseLists(Query[tuple[PurchaseListView, ...], Never]):
    """The lists marked "para comprar", oldest marked first; dismissed ones only when asked."""

    include_dismissed: bool = False
