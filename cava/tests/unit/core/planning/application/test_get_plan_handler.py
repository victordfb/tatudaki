import uuid
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from cava.core.planning.application.handlers.get_plan_handler import GetPlanHandler
from cava.core.planning.application.queries.get_plan import (
    AppliedCouponView,
    BuyPlanView,
    CheapestPerItemView,
    EarnedCashbackView,
    ExtraItemView,
    GetPlan,
    LateItemView,
    OptimisticOrderView,
    PlannedItemView,
    PlanNotFound,
    SingleStoreView,
    UnfulfillableLineView,
)
from cava.core.planning.domain.baselines import SingleStoreBaseline
from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId, ExtraItem, PlannedItem, SourceOrder
from cava.core.planning.domain.cashback import CashbackKind, CashbackRule
from cava.core.planning.domain.coupon import AmountOff, Coupon, CouponCode, CouponVerification, FreeShipping
from cava.core.planning.domain.offer import Offer, OfferId, ShippingRule
from cava.core.planning.domain.plan_problem import (
    Allocation,
    CouponUse,
    PlanProblem,
    PlanSolution,
    UnfulfillableLine,
    UnfulfillableReason,
)
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId, UsefulExtraDraft
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, PlanningMode, ProductId, Quantity
from cava.core.planning.infrastructure.in_memory import InMemoryBuyPlanRepository, InMemoryShoppingListRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok

NOW = datetime(2026, 12, 20, 14, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM = OrderGroup("Kabum")
MERCADO_LIVRE_XYZ = OrderGroup("Mercado Livre", "XYZ")
MELIUZ_AT_KABUM = CashbackRule("Kabum", "Méliuz", CashbackKind.PORTAL, Decimal(3))
KABUM_OWN_PROGRAM = CashbackRule("Kabum", "Kabum", CashbackKind.SOURCE_PROGRAM, Decimal(1))


def an_offer(offer_id: str, product: str, group: OrderGroup, method: PaymentMethod, price: str) -> Offer:
    return Offer(
        offer_id=OfferId(offer_id),
        product_id=ProductId(product),
        order_group=group,
        condition=Condition.NEW,
        unit_prices=frozendict({method: Money.of(price)}),
        stock=None,
        per_customer_limit=None,
        seen_at=NOW,
        expected_arrival=None,
    )


@pytest.fixture
def saved_plan() -> tuple[GetPlanHandler, BuyPlan]:
    return a_saved_plan()


def a_saved_plan(
    kabum_coupon: Coupon | None = None,
    unverified_coupons: tuple[Coupon, ...] = (),
    cashback_rules: tuple[CashbackRule, ...] = (),
) -> tuple[GetPlanHandler, BuyPlan]:
    created = ShoppingList.create(
        ShoppingListId.new(),
        "Upgrade",
        PlanningMode.PURCHASE,
        [
            LineDraft("SSD 1TB", 2, ("ssd-1tb",), False, ("ref-ssd",)),
            LineDraft("Cabo SATA", 1, ("cabo-sata",), False, ()),
        ],
        NOW,
    )
    assert isinstance(created, Ok)
    shopping_list = created.value
    offers = [
        an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, PaymentMethod.PIX, "280.00"),
        an_offer("ml-xyz-cabo-sata", "cabo-sata", MERCADO_LIVRE_XYZ, PaymentMethod.CARD, "30.00"),
    ]
    rules = [ShippingRule(KABUM, Money.of("25.00")), ShippingRule(MERCADO_LIVRE_XYZ, Money.of("12.50"))]
    verified_coupons = () if kabum_coupon is None else (kabum_coupon,)
    coupons = verified_coupons + unverified_coupons
    built = PlanProblem.build(
        shopping_list.lines, offers, rules, coupons=coupons, cashback_rules=cashback_rules, planned_at=NOW
    )
    assert isinstance(built, Ok)
    solution = PlanSolution(
        (
            Allocation(1, OfferId("kabum-ssd-1tb"), PaymentMethod.PIX, Quantity(2)),
            Allocation(2, OfferId("ml-xyz-cabo-sata"), PaymentMethod.CARD, Quantity(1)),
        ),
        proven_optimal=True,
        coupon_uses=tuple(CouponUse(coupon.order_group, coupon.code) for coupon in verified_coupons),
        optimistic_coupon_uses=tuple(CouponUse(coupon.order_group, coupon.code) for coupon in coupons)
        if unverified_coupons
        else None,
    )
    plan = BuyPlan.from_solution(BuyPlanId.new(), shopping_list, built.value, solution, NOW)
    shopping_lists = InMemoryShoppingListRepository()
    buy_plans = InMemoryBuyPlanRepository()
    shopping_lists.add(shopping_list)
    buy_plans.add(plan)
    return GetPlanHandler(buy_plans, shopping_lists), plan


def test_the_view_carries_orders_items_and_totals(saved_plan: tuple[GetPlanHandler, BuyPlan]) -> None:
    handler, plan = saved_plan

    result = handler.handle(GetPlan(plan.buy_plan_id.value))

    assert isinstance(result, Ok)
    view = result.value
    assert view.buy_plan_id == plan.buy_plan_id.value
    assert view.shopping_list_id == plan.shopping_list_id.value
    assert view.shopping_list_name == "Upgrade"
    assert view.created_at == NOW
    assert view.pay_now == Money.of("627.50")
    kabum, mercado_livre = view.source_orders
    assert (kabum.source, kabum.seller, kabum.display_name) == ("Kabum", None, "Kabum")
    assert kabum.payment_method == "pix"
    assert (kabum.subtotal, kabum.shipping, kabum.total) == (Money.of("560.00"), Money.of("25.00"), Money.of("585.00"))
    assert (kabum.coupons, kabum.free_shipping_coupon, kabum.discount) == ((), None, Money.zero())
    assert kabum.items == (
        PlannedItemView(
            line_number=1,
            line_label="SSD 1TB",
            product_id="ssd-1tb",
            offer_id="kabum-ssd-1tb",
            payment_method="pix",
            quantity=2,
            unit_price=Money.of("280.00"),
            subtotal=Money.of("560.00"),
            refs=("ref-ssd",),
        ),
    )
    assert (mercado_livre.source, mercado_livre.seller) == ("Mercado Livre", "XYZ")
    assert mercado_livre.display_name == "Mercado Livre \u00b7 XYZ"
    assert mercado_livre.total == Money.of("42.50")
    assert mercado_livre.payment_method == "card"
    assert mercado_livre.items[0].payment_method == "card"
    assert mercado_livre.items[0].refs == ()


def test_without_unverified_coupons_the_optimistic_figures_equal_the_primary_ones(
    saved_plan: tuple[GetPlanHandler, BuyPlan],
) -> None:
    handler, plan = saved_plan

    result = handler.handle(GetPlan(plan.buy_plan_id.value))

    assert isinstance(result, Ok)
    kabum, mercado_livre = result.value.source_orders
    assert kabum.optimistic == OptimisticOrderView(
        Money.of("25.00"), (), None, Money.zero(), Money.of("585.00"), (), Money.zero(), Money.of("585.00")
    )
    assert mercado_livre.optimistic == OptimisticOrderView(
        Money.of("12.50"), (), None, Money.zero(), Money.of("42.50"), (), Money.zero(), Money.of("42.50")
    )
    assert result.value.optimistic_pay_now == result.value.pay_now == Money.of("627.50")


def test_the_view_carries_the_free_shipping_coupon_that_waives_the_shipping_of_an_order() -> None:
    handler, plan = a_saved_plan(
        Coupon(CouponCode("FRETEGRATIS"), KABUM, FreeShipping(), verification=CouponVerification.VERIFIED)
    )

    result = handler.handle(GetPlan(plan.buy_plan_id.value))

    assert isinstance(result, Ok)
    kabum, mercado_livre = result.value.source_orders
    assert (kabum.shipping, kabum.free_shipping_coupon, kabum.total) == (
        Money.zero(),
        "FRETEGRATIS",
        Money.of("560.00"),
    )
    assert kabum.optimistic == OptimisticOrderView(
        Money.zero(), (), "FRETEGRATIS", Money.zero(), Money.of("560.00"), (), Money.zero(), Money.of("560.00")
    )
    assert mercado_livre.free_shipping_coupon is None
    assert result.value.pay_now == result.value.optimistic_pay_now == Money.of("602.50")


def test_the_view_maps_the_optimistic_outcome_of_the_unverified_coupons() -> None:
    handler, plan = a_saved_plan(
        unverified_coupons=(
            Coupon(CouponCode("FRETEKABUM"), KABUM, FreeShipping()),
            Coupon(CouponCode("XYZ10"), MERCADO_LIVRE_XYZ, AmountOff(Money.of("10.00"))),
        )
    )

    result = handler.handle(GetPlan(plan.buy_plan_id.value))

    assert isinstance(result, Ok)
    view = result.value
    kabum, mercado_livre = view.source_orders
    assert (kabum.shipping, kabum.free_shipping_coupon, kabum.total) == (Money.of("25.00"), None, Money.of("585.00"))
    assert kabum.optimistic == OptimisticOrderView(
        Money.zero(), (), "FRETEKABUM", Money.zero(), Money.of("560.00"), (), Money.zero(), Money.of("560.00")
    )
    assert (mercado_livre.coupons, mercado_livre.discount) == ((), Money.zero())
    assert mercado_livre.optimistic == OptimisticOrderView(
        Money.of("12.50"),
        (AppliedCouponView("XYZ10", Money.of("10.00")),),
        None,
        Money.of("10.00"),
        Money.of("32.50"),
        (),
        Money.zero(),
        Money.of("32.50"),
    )
    assert view.pay_now == Money.of("627.50")
    assert view.optimistic_pay_now == Money.of("592.50")


def test_the_view_carries_the_applied_coupons_and_the_discount_of_each_order() -> None:
    handler, plan = a_saved_plan(
        Coupon(CouponCode("tatu60"), KABUM, AmountOff(Money.of("60.00")), verification=CouponVerification.VERIFIED)
    )

    result = handler.handle(GetPlan(plan.buy_plan_id.value))

    assert isinstance(result, Ok)
    kabum, mercado_livre = result.value.source_orders
    assert kabum.coupons == (AppliedCouponView("TATU60", Money.of("60.00")),)
    assert kabum.discount == Money.of("60.00")
    assert kabum.total == Money.of("525.00")
    assert (mercado_livre.coupons, mercado_livre.discount) == ((), Money.zero())
    assert result.value.pay_now == Money.of("567.50")


def test_the_view_carries_the_cashback_and_the_real_total_of_each_order_and_of_the_plan() -> None:
    handler, plan = a_saved_plan(cashback_rules=(MELIUZ_AT_KABUM, KABUM_OWN_PROGRAM))

    result = handler.handle(GetPlan(plan.buy_plan_id.value))

    assert isinstance(result, Ok)
    view = result.value
    kabum, mercado_livre = view.source_orders
    assert kabum.earned_cashback == (
        EarnedCashbackView(provider="Méliuz", kind="portal", amount=Money.of("16.80")),
        EarnedCashbackView(provider="Kabum", kind="source_program", amount=Money.of("5.60")),
    )
    assert (kabum.total, kabum.cashback, kabum.real_total) == (
        Money.of("585.00"),
        Money.of("22.40"),
        Money.of("562.60"),
    )
    assert (mercado_livre.earned_cashback, mercado_livre.cashback, mercado_livre.real_total) == (
        (),
        Money.zero(),
        Money.of("42.50"),
    )
    assert kabum.optimistic.earned_cashback == kabum.earned_cashback
    assert (kabum.optimistic.cashback, kabum.optimistic.real_total) == (Money.of("22.40"), Money.of("562.60"))
    assert (view.pay_now, view.cashback, view.real_total) == (Money.of("627.50"), Money.of("22.40"), Money.of("605.10"))
    assert (view.optimistic_cashback, view.optimistic_real_total) == (Money.of("22.40"), Money.of("605.10"))


def test_the_optimistic_view_carries_the_cashback_left_by_the_unverified_coupons() -> None:
    handler, plan = a_saved_plan(
        unverified_coupons=(Coupon(CouponCode("TATU60"), KABUM, AmountOff(Money.of("60.00"))),),
        cashback_rules=(MELIUZ_AT_KABUM,),
    )

    result = handler.handle(GetPlan(plan.buy_plan_id.value))

    assert isinstance(result, Ok)
    view = result.value
    kabum, _ = view.source_orders
    assert (kabum.cashback, kabum.real_total) == (Money.of("16.80"), Money.of("568.20"))
    assert kabum.optimistic.earned_cashback == (
        EarnedCashbackView(provider="Méliuz", kind="portal", amount=Money.of("15.00")),
    )
    assert (kabum.optimistic.total, kabum.optimistic.cashback, kabum.optimistic.real_total) == (
        Money.of("525.00"),
        Money.of("15.00"),
        Money.of("510.00"),
    )
    assert (view.cashback, view.real_total) == (Money.of("16.80"), Money.of("610.70"))
    assert (view.optimistic_cashback, view.optimistic_real_total) == (Money.of("15.00"), Money.of("552.50"))


def test_an_unknown_plan_is_not_found(saved_plan: tuple[GetPlanHandler, BuyPlan]) -> None:
    handler, _ = saved_plan
    unknown_id = uuid.uuid7()

    result = handler.handle(GetPlan(unknown_id))

    assert result == Err(PlanNotFound(unknown_id))


def test_the_view_lists_the_extras_of_each_order_apart_from_its_items() -> None:
    created = ShoppingList.create(
        ShoppingListId.new(),
        "Upgrade",
        PlanningMode.PURCHASE,
        [LineDraft("Fan", 2, ("fan",), False, ("pc-1",))],
        NOW,
        useful_extras=[UsefulExtraDraft("Pasta térmica", ("pasta",))],
    )
    assert isinstance(created, Ok)
    shopping_list = created.value
    offers = [
        an_offer("kabum-fan", "fan", KABUM, PaymentMethod.PIX, "20.00"),
        an_offer("kabum-pasta", "pasta", KABUM, PaymentMethod.PIX, "25.00"),
    ]
    built = PlanProblem.build(
        shopping_list.lines,
        offers,
        [ShippingRule(KABUM, Money.zero())],
        planned_at=NOW,
        useful_extras=shopping_list.useful_extras,
    )
    assert isinstance(built, Ok)
    allocations = (
        Allocation(1, OfferId("kabum-fan"), PaymentMethod.PIX, Quantity(3)),
        Allocation(None, OfferId("kabum-pasta"), PaymentMethod.PIX, Quantity(1)),
    )
    plan = BuyPlan.from_solution(BuyPlanId.new(), shopping_list, built.value, PlanSolution(allocations, True), NOW)
    shopping_lists, buy_plans = InMemoryShoppingListRepository(), InMemoryBuyPlanRepository()
    shopping_lists.add(shopping_list)
    buy_plans.add(plan)

    result = GetPlanHandler(buy_plans, shopping_lists).handle(GetPlan(plan.buy_plan_id.value))

    assert isinstance(result, Ok)
    [order] = result.value.source_orders
    assert [(item.quantity, item.refs) for item in order.items] == [(2, ("pc-1",))]
    assert order.extras == (
        ExtraItemView(1, "Fan", "fan", "kabum-fan", "pix", 1, Money.of("20.00"), Money.of("20.00")),
        ExtraItemView(None, "Pasta térmica", "pasta", "kabum-pasta", "pix", 1, Money.of("25.00"), Money.of("25.00")),
    )
    assert not hasattr(order.extras[0], "refs")
    assert (order.subtotal, result.value.pay_now) == (Money.of("85.00"), Money.of("85.00"))


def test_an_order_without_extras_shows_none(saved_plan: tuple[GetPlanHandler, BuyPlan]) -> None:
    handler, plan = saved_plan

    result = handler.handle(GetPlan(plan.buy_plan_id.value))

    assert isinstance(result, Ok)
    assert [order.extras for order in result.value.source_orders] == [(), ()]


@pytest.mark.parametrize(
    ("data_as_of", "uses_stale_data"),
    [(NOW, False), (NOW - timedelta(days=2), True), (None, False)],
    ids=["fresh", "stale", "saved before it was recorded"],
)
def test_the_view_shows_the_stale_flag_and_the_as_of(data_as_of: datetime | None, uses_stale_data: bool) -> None:
    _, plan = a_saved_plan()
    shopping_lists, buy_plans = InMemoryShoppingListRepository(), InMemoryBuyPlanRepository()
    created = ShoppingList.create(
        plan.shopping_list_id, "Upgrade", PlanningMode.PURCHASE, [LineDraft("SSD 1TB", 2, ("ssd-1tb",), False, ())], NOW
    )
    assert isinstance(created, Ok)
    shopping_lists.add(created.value)
    buy_plans.add(replace(plan, data_as_of=data_as_of, uses_stale_data=uses_stale_data))

    result = GetPlanHandler(buy_plans, shopping_lists).handle(GetPlan(plan.buy_plan_id.value))

    assert isinstance(result, Ok)
    assert (result.value.data_as_of, result.value.uses_stale_data) == (data_as_of, uses_stale_data)


def test_the_view_shows_the_deadline_the_arrivals_and_the_late_items() -> None:
    deadline, late_arrival = date(2027, 1, 15), date(2027, 1, 18)
    card, price = PaymentMethod.CARD, Money.of("20.00")
    order = SourceOrder(
        KABUM,
        (
            PlannedItem(1, "SSD", ProductId("ssd"), OfferId("k-ssd"), card, Quantity(1), price, (), deadline),
            PlannedItem(2, "Fan", ProductId("fan"), OfferId("k-fan"), card, Quantity(2), price, (), late_arrival),
        ),
        Money.zero(),
        extras=(ExtraItem(2, "Fan", ProductId("fan"), OfferId("k-fan-b"), card, Quantity(1), price, late_arrival),),
    )
    created = ShoppingList.create(
        ShoppingListId.new(), "Upgrade", PlanningMode.PURCHASE, [LineDraft("SSD", 1, ("ssd",), False, ())], NOW
    )
    assert isinstance(created, Ok)
    shopping_lists, buy_plans = InMemoryShoppingListRepository(), InMemoryBuyPlanRepository()
    shopping_lists.add(created.value)
    plan = BuyPlan(BuyPlanId.new(), created.value.shopping_list_id, NOW, (order,), NOW, deadline=deadline)
    buy_plans.add(plan)

    result = GetPlanHandler(buy_plans, shopping_lists).handle(GetPlan(plan.buy_plan_id.value))

    assert isinstance(result, Ok)
    view = result.value
    assert (view.deadline, view.deadline_met) == (deadline, False)
    assert view.late_items == (
        LateItemView(2, "Fan", "k-fan", 2, late_arrival, 3),
        LateItemView(2, "Fan", "k-fan-b", 1, late_arrival, 3),
    )
    [order_view] = view.source_orders
    assert [item.expected_arrival for item in order_view.items] == [deadline, late_arrival]
    assert [extra.expected_arrival for extra in order_view.extras] == [late_arrival]


def test_a_view_without_a_deadline_shows_none(saved_plan: tuple[GetPlanHandler, BuyPlan]) -> None:
    handler, plan = saved_plan

    result = handler.handle(GetPlan(plan.buy_plan_id.value))

    assert isinstance(result, Ok)
    assert (result.value.deadline, result.value.deadline_met, result.value.late_items) == (None, None, ())


def view_of(plan: BuyPlan) -> BuyPlanView:
    created = ShoppingList.create(
        plan.shopping_list_id, "Upgrade", PlanningMode.PURCHASE, [LineDraft("SSD", 1, ("ssd",), False, ())], NOW
    )
    assert isinstance(created, Ok)
    shopping_lists, buy_plans = InMemoryShoppingListRepository(), InMemoryBuyPlanRepository()
    shopping_lists.add(created.value)
    buy_plans.add(plan)
    result = GetPlanHandler(buy_plans, shopping_lists).handle(GetPlan(plan.buy_plan_id.value))
    assert isinstance(result, Ok)
    return result.value


def test_the_view_shows_the_unfulfillable_lines_with_their_reasons_and_refs(
    saved_plan: tuple[GetPlanHandler, BuyPlan],
) -> None:
    _, plan = saved_plan
    refs = ("TDK-000101", "TDK-000104")
    rtx = UnfulfillableLine(3, "RTX 5070", Quantity(3), UnfulfillableReason.INSUFFICIENT_STOCK, refs, 2)
    fan = UnfulfillableLine(4, "Fan", Quantity(1), UnfulfillableReason.ONLY_STALE_OFFERS, ())

    view = view_of(replace(plan, unfulfillable_lines=(rtx, fan)))

    assert view.is_complete is False
    assert view.unfulfillable_lines == (
        UnfulfillableLineView(3, "RTX 5070", 3, "insufficient_stock", 2, "insufficient stock (2 of 3)", refs),
        UnfulfillableLineView(4, "Fan", 1, "only_stale_offers", None, "only stale offers", ()),
    )


def test_the_view_shows_both_savings_and_names_the_store(saved_plan: tuple[GetPlanHandler, BuyPlan]) -> None:
    _, plan = saved_plan
    baseline = SingleStoreBaseline(MERCADO_LIVRE_XYZ, Money.of("700.00"))

    view = view_of(replace(plan, single_store=baseline, cheapest_per_item_total=Money.of("600.00")))

    assert view.real_total == Money.of("627.50")
    assert view.single_store == SingleStoreView(
        source="Mercado Livre",
        seller="XYZ",
        display_name="Mercado Livre \u00b7 XYZ",
        total=Money.of("700.00"),
        saving=Money.of("72.50"),
        saving_percent=Decimal("10.4"),
    )
    assert view.cheapest_per_item == CheapestPerItemView(Money.of("600.00"), Money.of("-27.50"), Decimal("-4.6"))


@pytest.mark.parametrize("proven_optimal", [True, False, None])
def test_the_view_shows_whether_the_plan_is_proven_optimal(
    saved_plan: tuple[GetPlanHandler, BuyPlan], proven_optimal: bool | None
) -> None:
    _, plan = saved_plan

    view = view_of(replace(plan, proven_optimal=proven_optimal))

    assert view.proven_optimal is proven_optimal
    assert (view.is_complete, view.unfulfillable_lines) == (True, ())


@pytest.mark.parametrize(
    ("count", "notice"),
    [
        (None, None),
        (0, None),
        (1, "1 anúncio aguardando revisão"),
        (2, "2 anúncios aguardando revisão"),
        (11, "11 anúncios aguardando revisão"),
    ],
)
def test_the_view_shows_how_many_listings_awaited_review(
    saved_plan: tuple[GetPlanHandler, BuyPlan], count: int | None, notice: str | None
) -> None:
    _, plan = saved_plan

    view = view_of(replace(plan, listings_awaiting_review=count))

    assert (view.listings_awaiting_review, view.awaiting_review_notice) == (count, notice)


def test_a_view_without_recorded_baselines_shows_none(saved_plan: tuple[GetPlanHandler, BuyPlan]) -> None:
    _, plan = saved_plan

    view = view_of(replace(plan, single_store=None, cheapest_per_item_total=None))

    assert (view.single_store, view.cheapest_per_item) == (None, None)


def test_the_late_items_of_the_view_carry_the_refs_of_their_line(saved_plan: tuple[GetPlanHandler, BuyPlan]) -> None:
    _, plan = saved_plan
    late_arrival = date(2027, 1, 18)
    orders = tuple(
        replace(order, items=tuple(replace(item, expected_arrival=late_arrival) for item in order.items))
        for order in plan.source_orders
    )

    view = view_of(replace(plan, source_orders=orders, deadline=date(2027, 1, 15)))

    assert [(late.line_number, late.refs) for late in view.late_items] == [(1, ("ref-ssd",)), (2, ())]
