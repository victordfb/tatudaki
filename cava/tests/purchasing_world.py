"""Builders shared by the purchase tracking tests: plans, orders and purchases written by hand."""

import uuid
from datetime import datetime

from cava.core.planning.domain.buy_plan import (
    AppliedCoupon,
    BuyPlan,
    BuyPlanId,
    ExtraItem,
    PlannedItem,
    SourceOrder,
)
from cava.core.planning.domain.coupon import CouponCode
from cava.core.planning.domain.offer import OfferId
from cava.core.planning.domain.plan_problem import UnfulfillableLine
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, PlanningMode, ProductId, Quantity
from cava.core.purchasing.application.ports.planned_plans import PlannedList, PlannedPlan
from cava.core.purchasing.domain.coupon_use import CouponUseOutcome
from cava.core.purchasing.domain.planned_order import PlannedOrder
from cava.core.purchasing.domain.purchase import Purchase, PurchasedItem
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok


def sao_paulo(day: int, hour: int = 10, minute: int = 0, month: int = 12) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=BUSINESS_TIME_ZONE)


NOW = sao_paulo(28)


def a_planned_order(
    order_number: int = 1,
    *,
    source: str = "Kabum",
    seller: str | None = None,
    total: str = "4196.70",
    shipping: str = "30.00",
    items: tuple[PurchasedItem, ...] = (PurchasedItem("kabum-ryzen", 1, 1),),
    coupon_codes: tuple[str, ...] = (),
) -> PlannedOrder:
    return PlannedOrder(
        order_number, source, seller, Money.of(total), Money.of(shipping), items, coupon_codes=coupon_codes
    )


def a_planned_plan(
    shopping_list_id: uuid.UUID,
    version: int,
    *orders: PlannedOrder,
    plan_id: uuid.UUID | None = None,
    created_at: datetime = NOW,
) -> PlannedPlan:
    return PlannedPlan(plan_id or uuid.uuid7(), shopping_list_id, version, created_at, tuple(orders))


def a_planned_list(
    shopping_list_id: uuid.UUID, name: str = "Upgrade", mode: str = "purchase", product_ids: tuple[str, ...] = ("p",)
) -> PlannedList:
    return PlannedList(shopping_list_id, name, mode, product_ids)


def a_purchase(
    *,
    shopping_list_id: uuid.UUID | None = None,
    plan_id: uuid.UUID | None = None,
    order_number: int = 1,
    source: str = "Kabum",
    seller: str | None = None,
    planned_total: str = "4196.70",
    planned_shipping: str = "30.00",
    amount_paid: str = "4230.00",
    placed_at: datetime | None = None,
    recorded_at: datetime | None = None,
    recorded_by: str = "victor",
    items: tuple[PurchasedItem, ...] = (PurchasedItem("kabum-ryzen", 1, 1),),
    coupon_codes: tuple[str, ...] = (),
    tracking: str | None = None,
    shipping_paid: str | None = None,
) -> Purchase:
    return Purchase.record(
        shopping_list_id=shopping_list_id or uuid.uuid7(),
        plan_id=plan_id or uuid.uuid7(),
        order_number=order_number,
        source=source,
        seller=seller,
        planned_total=Money.of(planned_total),
        planned_shipping=Money.of(planned_shipping),
        amount_paid=Money.of(amount_paid),
        placed_at=placed_at or NOW,
        recorded_at=recorded_at or placed_at or NOW,
        recorded_by=recorded_by,
        items=items,
        coupon_codes=coupon_codes,
        tracking=tracking,
        shipping_paid=None if shipping_paid is None else Money.of(shipping_paid),
    )


def a_shopping_list(
    name: str = "Upgrade",
    drafts: tuple[LineDraft, ...] = (LineDraft("Ryzen", 1, ("ryzen",), False, ("ref",)),),
    created_at: datetime | None = None,
    mode: PlanningMode = PlanningMode.PURCHASE,
    shopping_list_id: ShoppingListId | None = None,
) -> ShoppingList:
    created = ShoppingList.create(
        shopping_list_id or ShoppingListId.new(), name, mode, drafts, created_at or sao_paulo(1)
    )
    assert isinstance(created, Ok)
    return created.value


def a_planned_item(
    line_number: int, offer_id: str, product: str, quantity: int, unit_price: str, label: str = "Line"
) -> PlannedItem:
    return PlannedItem(
        line_number,
        f"{label} {line_number}",
        ProductId(product),
        OfferId(offer_id),
        PaymentMethod.CARD,
        Quantity(quantity),
        Money.of(unit_price),
        ("ref",),
    )


def an_extra(
    line_number: int | None, offer_id: str, product: str, quantity: int, unit_price: str, label: str = "Extra"
) -> ExtraItem:
    return ExtraItem(
        line_number,
        label,
        ProductId(product),
        OfferId(offer_id),
        PaymentMethod.CARD,
        Quantity(quantity),
        Money.of(unit_price),
    )


def a_source_order(
    group: OrderGroup,
    *items: PlannedItem,
    shipping: str = "0.00",
    coupons: tuple[tuple[str, str], ...] = (),
    free_shipping_coupon: str | None = None,
    extras: tuple[ExtraItem, ...] = (),
) -> SourceOrder:
    return SourceOrder(
        group,
        tuple(items),
        Money.of(shipping),
        coupons=tuple(AppliedCoupon(CouponCode(code), Money.of(discount)) for code, discount in coupons),
        free_shipping_coupon=None if free_shipping_coupon is None else CouponCode(free_shipping_coupon),
        extras=extras,
    )


def a_buy_plan(
    shopping_list_id: ShoppingListId,
    created_at: datetime,
    *orders: SourceOrder,
    buy_plan_id: BuyPlanId | None = None,
    data_as_of: datetime | None = None,
    uses_stale_data: bool = False,
    unfulfillable: tuple[UnfulfillableLine, ...] = (),
) -> BuyPlan:
    return BuyPlan(
        buy_plan_id or BuyPlanId.new(),
        shopping_list_id,
        created_at,
        tuple(orders),
        data_as_of=data_as_of,
        uses_stale_data=uses_stale_data,
        unfulfillable_lines=unfulfillable,
    )


class Tracking:
    """The Purchasing handlers over in-memory adapters, with one marked or markable list of two plan versions."""

    def __init__(
        self,
        *,
        mode: str = "purchase",
        name: str = "Upgrade",
        orders: tuple[PlannedOrder, ...] | None = None,
        versions: int = 2,
        limits: dict[str, int] | None = None,
        outcomes: dict[str, CouponUseOutcome] | None = None,
    ) -> None:
        from cava.core.purchasing.application.handlers.dismiss_purchase_list_handler import DismissPurchaseListHandler
        from cava.core.purchasing.application.handlers.get_purchase_status_handler import GetPurchaseStatusHandler
        from cava.core.purchasing.application.handlers.list_purchase_lists_handler import ListPurchaseListsHandler
        from cava.core.purchasing.application.handlers.mark_list_to_buy_handler import MarkListToBuyHandler
        from cava.core.purchasing.application.handlers.record_arrival_handler import RecordArrivalHandler
        from cava.core.purchasing.application.handlers.record_purchase_handler import RecordPurchaseHandler
        from cava.core.purchasing.infrastructure.in_memory import (
            FakeCouponUseVerifier,
            InMemoryOfferLimits,
            InMemoryPlannedPlans,
            InMemoryPurchaseListRepository,
            InMemoryPurchaseRepository,
        )
        from cava.core.shared_kernel.business_calendar import BusinessCalendar
        from cava.core.shared_kernel.clock import FakeClock

        self.list_id = uuid.uuid7()
        self.clock = FakeClock(NOW)
        self.orders = (
            orders
            if orders is not None
            else (
                a_planned_order(1, source="Kabum", total="4196.70", shipping="30.00"),
                a_planned_order(
                    2, source="Pichau", total="900.00", shipping="20.00", items=(PurchasedItem("pichau-ssd", 2, 2),)
                ),
                a_planned_order(
                    3, source="Terabyte", total="300.00", shipping="10.00", items=(PurchasedItem("tera-fan", 3, 1),)
                ),
            )
        )
        self.v1 = a_planned_plan(self.list_id, 1, a_planned_order(1, total="4000.00"), created_at=sao_paulo(20))
        self.v2 = a_planned_plan(self.list_id, 2, *self.orders, created_at=sao_paulo(21))
        self.info = a_planned_list(self.list_id, name=name, mode=mode)
        self.planned_plans = InMemoryPlannedPlans((self.v1, self.v2)[:versions], (self.info,))
        self.purchase_lists = InMemoryPurchaseListRepository()
        self.purchases = InMemoryPurchaseRepository(self.purchase_lists)
        self.coupon_use = FakeCouponUseVerifier(outcomes)
        self.limits = InMemoryOfferLimits(limits)
        self.mark = MarkListToBuyHandler(self.purchase_lists, self.planned_plans, self.clock)
        self.dismiss = DismissPurchaseListHandler(self.purchase_lists, self.clock)
        self.record = RecordPurchaseHandler(
            self.purchase_lists, self.purchases, self.planned_plans, self.coupon_use, self.limits, self.clock
        )
        self.arrival = RecordArrivalHandler(self.purchases, BusinessCalendar(), self.clock)
        self.status = GetPurchaseStatusHandler(
            self.purchase_lists, self.purchases, self.planned_plans, self.limits, self.clock
        )
        self.lists = ListPurchaseListsHandler(self.purchase_lists, self.purchases, self.planned_plans)
