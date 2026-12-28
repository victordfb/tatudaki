from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from cava.core.purchasing.application.commands.record_purchase import LimitWarning
from cava.core.shared_kernel.messaging import Query
from cava.core.shared_kernel.money import Money


@dataclass(frozen=True, slots=True)
class PurchaseListNotMarked:
    shopping_list_id: UUID

    @property
    def message(self) -> str:
        return f"shopping list {self.shopping_list_id} is not marked to buy"


@dataclass(frozen=True, slots=True)
class OrderStatusView:
    order_number: int
    source: str
    seller: str | None
    planned_total: Money
    planned_shipping: Money
    state: Literal["recorded", "not_recorded"]
    purchase_id: UUID | None = None
    amount_paid: Money | None = None
    deviation_amount: Money | None = None
    deviation_percent: Decimal | None = None
    shipping_paid: Money | None = None
    shipping_deviation_amount: Money | None = None
    shipping_deviation_percent: Decimal | None = None
    tracking: str | None = None
    placed_at: datetime | None = None
    arrived_on: date | None = None
    arrival_business_days: int | None = None
    warnings: tuple[LimitWarning, ...] = ()  # only for an order that is not recorded


@dataclass(frozen=True, slots=True)
class AccuracyView:
    """The plan against the real checkouts, over the list's recorded purchases (BR-BP-34)."""

    planned: Money
    paid: Money
    deviation_amount: Money
    deviation_percent: Decimal | None
    planned_shipping: Money | None
    shipping_paid: Money | None
    shipping_deviation_amount: Money | None
    shipping_deviation_percent: Decimal | None
    total_target_percent: Decimal
    shipping_target_percent: Decimal
    total_within_target: bool | None
    shipping_within_target: bool | None


@dataclass(frozen=True, slots=True)
class PurchaseStatusView:
    shopping_list_id: UUID
    name: str
    status: Literal["to_buy", "dismissed"]
    frozen: bool
    plan_id: UUID | None  # the latest plan; None when the list has none
    plan_version: int | None
    orders: tuple[OrderStatusView, ...]
    accuracy: AccuracyView
    dismissal_reason: str | None = None


@dataclass(frozen=True, slots=True)
class GetPurchaseStatus(Query[PurchaseStatusView, PurchaseListNotMarked]):
    """The latest plan of a marked list, order by order, with what was paid and how far it was from the plan."""

    shopping_list_id: UUID
