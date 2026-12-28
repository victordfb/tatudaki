from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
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
    arrival_is_estimated: bool = False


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
    arrival_is_estimated: bool = False


@dataclass(frozen=True, slots=True)
class LateItemView:
    """A bought item that arrives after the plan's deadline."""

    line_number: int | None  # None: a useful extra
    label: str
    offer_id: str
    quantity: int
    expected_arrival: date
    days_late: int  # calendar days
    refs: tuple[str, ...] = ()  # the line's; none for extras
    arrival_is_estimated: bool = False


@dataclass(frozen=True, slots=True)
class UnfulfillableLineView:
    """A requested line the plan does not buy at all."""

    line_number: int
    label: str
    quantity: int
    # "identifier_conflict" | "no_usable_identifier" | "ambiguous_model" |
    # "only_stale_offers" | "only_undated_offers" | "no_offers" | "insufficient_stock" | "no_valid_combination"
    reason: str
    available_units: int | None  # set only for "insufficient_stock"
    description: str
    refs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SingleStoreView:
    """The cheapest way to buy everything the plan covers in one order, and what the plan saves against it."""

    source: str
    seller: str | None
    display_name: str
    total: Money  # a real total: shipping, verified coupons and cashback included
    saving: Money
    saving_percent: Decimal  # of the total above, one decimal place


@dataclass(frozen=True, slots=True)
class CheapestPerItemView:
    """Buying each item where its unit price is lowest, shipping included, and what the plan saves against it."""

    total: Money
    saving: Money  # negative when that choice breaks a rule the plan respects and costs less
    saving_percent: Decimal  # of the total above, one decimal place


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
    shipping_basis: str | None = None  # "quote" | "rule" | "estimate"; None: saved before it was recorded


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
    data_as_of: datetime | None  # oldest price the plan buys at; None: nothing bought, or not recorded
    uses_stale_data: bool
    deadline: date | None
    deadline_met: bool | None  # None: the plan has no deadline, or buys nothing
    late_items: tuple[LateItemView, ...]  # the latest first
    is_complete: bool  # False: some lines are unfulfillable
    unfulfillable_lines: tuple[UnfulfillableLineView, ...]
    proven_optimal: bool | None  # False: a cheaper plan may exist; None: saved before it was recorded
    single_store: SingleStoreView | None  # None: no store sells everything, none was proven, or not recorded
    cheapest_per_item: CheapestPerItemView | None  # None: saved before it was recorded
    listings_awaiting_review: int | None  # when the plan was made; None: saved before it was recorded
    awaiting_review_notice: str | None  # pt-BR; None: no listing awaits review, or not recorded
    version: int = 1  # 1-based position among the list's plans
    status: Literal["current", "superseded"] = "current"  # only the latest plan of a list is current
    version_reasons: tuple[str, ...] = ()  # empty: not a kept re-plan version
    refresh_failed_sources: tuple[str, ...] | None = None  # None: nothing to refresh, or not recorded
    refresh_notice: str | None = None  # pt-BR; None: nothing failed to refresh


@dataclass(frozen=True, slots=True)
class PlanNotFound:
    buy_plan_id: UUID

    @property
    def message(self) -> str:
        return f"no buy plan {self.buy_plan_id}"


@dataclass(frozen=True, slots=True)
class GetPlan(Query[BuyPlanView, PlanNotFound]):
    buy_plan_id: UUID
