from dataclasses import dataclass
from datetime import date, datetime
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
    expected_arrival: date | None = None  # None: unknown, or saved before it was recorded


@dataclass(frozen=True, slots=True)
class ExtraItemView:
    """Units bought beyond need because they lower the real total; nobody ordered them, so there are no refs."""

    line_number: int | None  # None: a useful extra, not an extra unit of a line
    label: str
    product_id: str
    offer_id: str
    payment_method: str  # "pix" | "card"
    quantity: int
    unit_price: Money
    subtotal: Money
    expected_arrival: date | None = None  # None: unknown, or saved before it was recorded


@dataclass(frozen=True, slots=True)
class LateItemView:
    """A bought item that arrives after the plan's deadline."""

    line_number: int | None  # None: a useful extra
    label: str
    offer_id: str
    quantity: int
    expected_arrival: date
    days_late: int  # calendar days


@dataclass(frozen=True, slots=True)
class AppliedCouponView:
    code: str
    discount: Money


@dataclass(frozen=True, slots=True)
class EarnedCashbackView:
    provider: str
    kind: str  # "portal" | "source_program"
    amount: Money


@dataclass(frozen=True, slots=True)
class OptimisticOrderView:
    """The order if its unverified coupons also work; equal to the primary figures when they change nothing."""

    shipping: Money
    coupons: tuple[AppliedCouponView, ...]
    free_shipping_coupon: str | None
    discount: Money
    total: Money
    earned_cashback: tuple[EarnedCashbackView, ...]
    cashback: Money
    real_total: Money  # total - cashback


@dataclass(frozen=True, slots=True)
class SourceOrderView:
    source: str
    seller: str | None
    display_name: str
    payment_method: str  # "pix" | "card"
    items: tuple[PlannedItemView, ...]
    extras: tuple[ExtraItemView, ...]
    subtotal: Money  # items + extras
    shipping: Money
    coupons: tuple[AppliedCouponView, ...]
    free_shipping_coupon: str | None
    discount: Money
    total: Money  # subtotal + shipping - discount
    earned_cashback: tuple[EarnedCashbackView, ...]
    cashback: Money
    real_total: Money  # total - cashback, the cashback comes back later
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
    cashback: Money
    real_total: Money
    optimistic_cashback: Money
    optimistic_real_total: Money
    data_as_of: datetime | None  # oldest price the plan buys at; None: unknown, saved before it was recorded
    uses_stale_data: bool
    deadline: date | None
    deadline_met: bool | None  # None: the plan has no deadline
    late_items: tuple[LateItemView, ...]  # the latest first


@dataclass(frozen=True, slots=True)
class PlanNotFound:
    buy_plan_id: UUID

    @property
    def message(self) -> str:
        return f"no buy plan {self.buy_plan_id}"


@dataclass(frozen=True, slots=True)
class GetPlan(Query[BuyPlanView, PlanNotFound]):
    buy_plan_id: UUID
