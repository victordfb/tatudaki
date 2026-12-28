from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from cava.core.purchasing.application.commands.errors import InvalidPurchaseRequest, ListDismissed
from cava.core.shared_kernel.messaging import Command
from cava.core.shared_kernel.money import Money


@dataclass(frozen=True, slots=True)
class PlanNotFound:
    plan_id: UUID

    @property
    def message(self) -> str:
        return f"plan {self.plan_id} does not exist"


@dataclass(frozen=True, slots=True)
class PlanSuperseded:
    plan_id: UUID
    latest_plan_id: UUID

    @property
    def message(self) -> str:
        return f"plan {self.plan_id} was superseded; record against plan {self.latest_plan_id}"


@dataclass(frozen=True, slots=True)
class OrderNotFound:
    plan_id: UUID
    order_number: int

    @property
    def message(self) -> str:
        return f"plan {self.plan_id} has no order {self.order_number}"


@dataclass(frozen=True, slots=True)
class OrderAlreadyRecorded:
    purchase_id: UUID

    @property
    def message(self) -> str:
        return f"the order was already recorded as purchase {self.purchase_id}"


@dataclass(frozen=True, slots=True)
class ListNotMarkedToBuy:
    shopping_list_id: UUID

    @property
    def message(self) -> str:
        return f"shopping list {self.shopping_list_id} is not marked to buy"


@dataclass(frozen=True, slots=True)
class PlacedInTheFuture:
    placed_at: datetime

    @property
    def message(self) -> str:
        return f"the order cannot have been placed in the future: {self.placed_at.isoformat()}"


type RecordPurchaseError = (
    PlanNotFound
    | PlanSuperseded
    | OrderNotFound
    | OrderAlreadyRecorded
    | ListNotMarkedToBuy
    | ListDismissed
    | PlacedInTheFuture
    | InvalidPurchaseRequest
)

type CouponOutcomeName = Literal[
    "verified", "already_verified_later", "superseded", "expired_before_use", "unknown_coupon", "failed"
]


@dataclass(frozen=True, slots=True)
class CouponUseResult:
    code: str
    outcome: CouponOutcomeName


@dataclass(frozen=True, slots=True)
class LimitWarning:
    """The listing has a per-customer limit and a purchase of the last 30 days already bought it."""

    kind: Literal["per_cpf_limit_already_used"]
    offer_id: str
    limit: int
    units_bought: int
    latest_purchase_on: date


@dataclass(frozen=True, slots=True)
class PurchaseRecorded:
    purchase_id: UUID
    shopping_list_id: UUID
    plan_id: UUID
    order_number: int
    planned_total: Money
    amount_paid: Money
    deviation_amount: Money
    deviation_percent: Decimal | None
    planned_shipping: Money
    shipping_paid: Money | None
    shipping_deviation_amount: Money | None
    shipping_deviation_percent: Decimal | None
    tracking: str | None
    placed_at: datetime
    recorded_at: datetime
    recorded_by: str
    frozen_at: datetime
    coupon_codes: tuple[str, ...]
    coupon_results: tuple[CouponUseResult, ...]
    warnings: tuple[LimitWarning, ...]
    replayed: bool  # the same record was sent again: the stored purchase is returned


@dataclass(frozen=True, slots=True)
class RecordPurchase(Command[PurchaseRecorded, RecordPurchaseError]):
    """A person records one source order of the list's latest plan as bought (BR-BP-32).

    The first record freezes the list. `coupon_codes` are the codes really used (empty: none); without it the order's
    planned coupons count. `placed_at` defaults to now. Only a person sends it: never the scheduler or a consumer.
    """

    plan_id: UUID
    order_number: int
    amount_paid: Money
    recorded_by: str
    placed_at: datetime | None = None
    tracking: str | None = None
    shipping_paid: Money | None = None
    coupon_codes: tuple[str, ...] | None = None
