from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from cava.core.planning.application.queries.get_plan import (
    AppliedCouponView,
    BuyPlanView,
    CheapestPerItemView,
    ExtraItemView,
    LateItemView,
    OptimisticOrderView,
    PlannedItemView,
    SingleStoreView,
    SourceOrderView,
    UnfulfillableLineView,
)
from cava.core.planning.application.queries.list_plans import BuyPlanSummary
from cava.core.purchasing.application.commands.record_purchase import LimitWarning
from cava.core.purchasing.application.queries.get_purchase_status import (
    AccuracyView,
    OrderStatusView,
    PurchaseStatusView,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import NoHandlerRegistered, Request
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result

NOW = datetime(2026, 12, 28, 14, 30, tzinfo=BUSINESS_TIME_ZONE)
CREATED = datetime(2026, 12, 28, 10, 0, tzinfo=BUSINESS_TIME_ZONE)
DATA_AS_OF = datetime(2026, 12, 20, 17, 0, tzinfo=UTC)
LIST_ID = UUID("00000000-0000-0000-0000-0000000000a1")
PLAN_ID = UUID("00000000-0000-0000-0000-0000000000b1")
NEWER_PLAN_ID = UUID("00000000-0000-0000-0000-0000000000b2")


def money(amount: str) -> Money:
    return Money.of(amount)


def a_clock() -> FakeClock:
    return FakeClock(NOW)


class FakeMediator:
    """Records every request and answers by request type: a value (Ok), an Err, a callable, or a raised exception."""

    def __init__(self) -> None:
        self.sent: list[Request[Any, Any]] = []
        self._replies: dict[type, list[Any]] = {}

    def reply(self, request_type: type, *replies: Any) -> FakeMediator:
        """Scripted replies in order; the last one repeats. A reply is a Result, an exception to raise or a callable."""
        self._replies[request_type] = list(replies)
        return self

    def send(self, request: Request[Any, Any]) -> Result[Any, Any]:
        self.sent.append(request)
        replies = self._replies.get(type(request))
        if not replies:
            return Err(NoHandlerRegistered(type(request)))
        reply = replies.pop(0) if len(replies) > 1 else replies[0]
        if callable(reply):
            reply = reply(request)
        if isinstance(reply, BaseException):
            raise reply
        if isinstance(reply, Ok | Err):
            return reply
        return Ok(reply)

    def sent_types(self) -> list[type]:
        return [type(request) for request in self.sent]

    def sent_of[T](self, request_type: type[T]) -> list[T]:
        return [request for request in self.sent if isinstance(request, request_type)]


@dataclass
class Recorder:
    calls: list[str] = field(default_factory=list)

    def __call__(self) -> None:
        self.calls.append("changed")


def an_item(
    label: str = "Ryzen 7 7800X3D",
    quantity: int = 1,
    unit_price: str = "2000.00",
    line_number: int = 1,
    arrival: date | None = None,
    estimated: bool = False,
    payment: str = "pix",
) -> PlannedItemView:
    price = money(unit_price)
    return PlannedItemView(
        line_number=line_number,
        line_label=label,
        product_id="p1",
        offer_id="o1",
        payment_method=payment,
        quantity=quantity,
        unit_price=price,
        subtotal=price * quantity,
        refs=(),
        expected_arrival=arrival,
        arrival_is_estimated=estimated,
    )


def an_extra(label: str = "Pasta térmica", quantity: int = 1, unit_price: str = "20.00") -> ExtraItemView:
    price = money(unit_price)
    return ExtraItemView(
        line_number=None,
        label=label,
        product_id="p9",
        offer_id="o9",
        payment_method="pix",
        quantity=quantity,
        unit_price=price,
        subtotal=price * quantity,
    )


def an_order(
    display_name: str = "Kabum",
    items: tuple[PlannedItemView, ...] | None = None,
    extras: tuple[ExtraItemView, ...] = (),
    shipping: str = "30.00",
    shipping_basis: str | None = "quote",
    payment: str = "pix",
    coupons: tuple[AppliedCouponView, ...] = (),
    free_shipping_coupon: str | None = None,
    cashback: str = "0.00",
    optimistic_total: str | None = None,
    total: str | None = None,
) -> SourceOrderView:
    order_items = (an_item(),) if items is None else items
    subtotal = Money.total([item.subtotal for item in order_items] + [extra.subtotal for extra in extras])
    discount = Money.total([coupon.discount for coupon in coupons])
    order_total = money(total) if total is not None else subtotal + money(shipping) - discount
    back = money(cashback)
    optimistic_order_total = money(optimistic_total) if optimistic_total is not None else order_total
    return SourceOrderView(
        source=display_name.lower(),
        seller=None,
        display_name=display_name,
        payment_method=payment,
        items=order_items,
        extras=extras,
        subtotal=subtotal,
        shipping=money(shipping),
        coupons=coupons,
        free_shipping_coupon=free_shipping_coupon,
        discount=discount,
        total=order_total,
        earned_cashback=(),
        cashback=back,
        real_total=order_total - back,
        optimistic=OptimisticOrderView(
            shipping=money(shipping),
            coupons=coupons,
            free_shipping_coupon=free_shipping_coupon,
            discount=discount,
            total=optimistic_order_total,
            earned_cashback=(),
            cashback=back,
            real_total=optimistic_order_total - back,
        ),
        shipping_basis=shipping_basis,
    )


def a_plan(
    orders: tuple[SourceOrderView, ...] | None = None,
    plan_id: UUID = PLAN_ID,
    list_id: UUID = LIST_ID,
    name: str = "Upgrade",
    **overrides: Any,
) -> BuyPlanView:
    """The plan of the AC5.1 example by default: 2 orders, pay now 18.432,10, cashback 410,00."""
    source_orders = (
        (an_order("Kabum", total="10000.00"), an_order("Pichau", total="8432.10", payment="card"))
        if orders is None
        else orders
    )
    plan = BuyPlanView(
        buy_plan_id=plan_id,
        shopping_list_id=list_id,
        shopping_list_name=name,
        created_at=CREATED,
        source_orders=source_orders,
        pay_now=money("18432.10"),
        optimistic_pay_now=money("17900.00"),
        cashback=money("410.00"),
        real_total=money("18022.10"),
        optimistic_cashback=money("410.00"),
        optimistic_real_total=money("17490.00"),
        data_as_of=DATA_AS_OF,
        uses_stale_data=False,
        deadline=None,
        deadline_met=None,
        late_items=(),
        is_complete=True,
        unfulfillable_lines=(),
        proven_optimal=True,
        single_store=None,
        cheapest_per_item=None,
        listings_awaiting_review=None,
        awaiting_review_notice=None,
    )
    return replace(plan, **overrides)


def an_applied_coupon(code: str = "OFF150", discount: str = "150.00") -> AppliedCouponView:
    return AppliedCouponView(code, money(discount))


def a_late_item(
    label: str = "SSD",
    quantity: int = 2,
    arrival: date = date(2027, 1, 20),
    days_late: int = 5,
    estimated: bool = False,
) -> LateItemView:
    return LateItemView(
        line_number=1,
        label=label,
        offer_id="o1",
        quantity=quantity,
        expected_arrival=arrival,
        days_late=days_late,
        arrival_is_estimated=estimated,
    )


def an_unfulfillable(reason: str, available_units: int | None = None, line_number: int = 3) -> UnfulfillableLineView:
    return UnfulfillableLineView(
        line_number=line_number,
        label="Placa de vídeo",
        quantity=2,
        reason=reason,
        available_units=available_units,
        description="",
        refs=(),
    )


def a_single_store(total: str = "19000.00", saving: str = "977.90", percent: str = "5.1") -> SingleStoreView:
    return SingleStoreView("kabum", None, "Kabum", money(total), money(saving), Decimal(percent))


def a_cheapest_per_item(total: str = "18000.00", saving: str = "-50.00", percent: str = "-0.3") -> CheapestPerItemView:
    return CheapestPerItemView(money(total), money(saving), Decimal(percent))


def an_accuracy(
    planned: str = "4196.70",
    paid: str = "4230.00",
    deviation: str = "33.30",
    percent: str | None = "0.79",
    target: str = "2.00",
) -> AccuracyView:
    return AccuracyView(
        planned=money(planned),
        paid=money(paid),
        deviation_amount=money(deviation),
        deviation_percent=None if percent is None else Decimal(percent),
        planned_shipping=None,
        shipping_paid=None,
        shipping_deviation_amount=None,
        shipping_deviation_percent=None,
        total_target_percent=Decimal(target),
        shipping_target_percent=Decimal("10.00"),
        total_within_target=None,
        shipping_within_target=None,
    )


def a_warning() -> LimitWarning:
    return LimitWarning(
        kind="per_cpf_limit_already_used",
        offer_id="o1",
        limit=2,
        units_bought=2,
        latest_purchase_on=date(2026, 12, 20),
    )


def an_unrecorded_order_status(number: int = 1, planned: str = "4196.70") -> OrderStatusView:
    return OrderStatusView(
        order_number=number,
        source="kabum",
        seller=None,
        planned_total=money(planned),
        planned_shipping=money("30.00"),
        state="not_recorded",
    )


def a_recorded_order_status(
    number: int = 1,
    planned: str = "4196.70",
    paid: str = "4230.00",
    deviation: str = "33.30",
    percent: str | None = "0.79",
    shipping_deviation: str | None = None,
    shipping_percent: str | None = None,
    tracking: str | None = None,
) -> OrderStatusView:
    return OrderStatusView(
        order_number=number,
        source="kabum",
        seller=None,
        planned_total=money(planned),
        planned_shipping=money("30.00"),
        state="recorded",
        purchase_id=uuid4(),
        amount_paid=money(paid),
        deviation_amount=money(deviation),
        deviation_percent=None if percent is None else Decimal(percent),
        shipping_deviation_amount=None if shipping_deviation is None else money(shipping_deviation),
        shipping_deviation_percent=None if shipping_percent is None else Decimal(shipping_percent),
        tracking=tracking,
    )


def a_status(
    orders: tuple[OrderStatusView, ...],
    plan_id: UUID | None = PLAN_ID,
    status: str = "to_buy",
    accuracy: AccuracyView | None = None,
    dismissal_reason: str | None = None,
) -> PurchaseStatusView:
    return PurchaseStatusView(
        shopping_list_id=LIST_ID,
        name="Upgrade",
        status=status,  # type: ignore[arg-type]
        frozen=True,
        plan_id=plan_id,
        plan_version=1,
        orders=orders,
        accuracy=an_accuracy() if accuracy is None else accuracy,
        dismissal_reason=dismissal_reason,
    )


def a_summary(
    plan_id: UUID = PLAN_ID,
    list_id: UUID = LIST_ID,
    name: str = "Upgrade",
    created: datetime = CREATED,
    real_total: str = "18022.10",
) -> BuyPlanSummary:
    return BuyPlanSummary(
        buy_plan_id=plan_id,
        shopping_list_id=list_id,
        shopping_list_name=name,
        created_at=created,
        source_order_count=2,
        pay_now=money("18432.10"),
        cashback=money("410.00"),
        real_total=money(real_total),
        data_as_of=None,
        uses_stale_data=False,
        deadline=None,
        deadline_met=None,
        is_complete=True,
        proven_optimal=True,
    )


def a_work_function() -> Callable[[], int]:
    return lambda: 42
