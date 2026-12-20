from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from cava.core.shared_kernel.messaging import Query
from cava.core.shared_kernel.money import Money


@dataclass(frozen=True, slots=True)
class PlannedItemView:
    line_number: int
    line_label: str
    product_id: str
    offer_id: str
    payment_method: str  # "pix" | "card"
    quantity: int
    unit_price: Money
    subtotal: Money
    refs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AppliedCouponView:
    code: str
    discount: Money


@dataclass(frozen=True, slots=True)
class OptimisticOrderView:
    """The order if its unverified coupons also work; equal to the primary figures when they change nothing."""

    shipping: Money
    coupons: tuple[AppliedCouponView, ...]
    free_shipping_coupon: str | None
    discount: Money
    total: Money


@dataclass(frozen=True, slots=True)
class SourceOrderView:
    source: str
    seller: str | None
    display_name: str
    payment_method: str  # "pix" | "card"
    items: tuple[PlannedItemView, ...]
    subtotal: Money
    shipping: Money
    coupons: tuple[AppliedCouponView, ...]
    free_shipping_coupon: str | None
    discount: Money
    total: Money  # subtotal + shipping - discount
    optimistic: OptimisticOrderView


@dataclass(frozen=True, slots=True)
class BuyPlanView:
    buy_plan_id: UUID
    shopping_list_id: UUID
    shopping_list_name: str
    created_at: datetime
    source_orders: tuple[SourceOrderView, ...]
    pay_now: Money
    optimistic_pay_now: Money


@dataclass(frozen=True, slots=True)
class PlanNotFound:
    buy_plan_id: UUID

    @property
    def message(self) -> str:
        return f"no buy plan {self.buy_plan_id}"


@dataclass(frozen=True, slots=True)
class GetPlan(Query[BuyPlanView, PlanNotFound]):
    buy_plan_id: UUID
