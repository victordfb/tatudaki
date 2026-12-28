from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from cava.core.planning.domain.buy_plan import (
    AppliedCoupon,
    BuyPlan,
    BuyPlanId,
    CouponOutcome,
    ExtraItem,
    LateItem,
    PlannedItem,
    SourceOrder,
)
from cava.core.planning.domain.cashback import CashbackKind, CashbackRule, EarnedCashback
from cava.core.planning.domain.coupon import (
    AmountOff,
    Coupon,
    CouponCode,
    CouponDiscount,
    CouponMinimum,
    CouponMinimumBase,
    CouponPriceBase,
    CouponPriceBaseRule,
    CouponVerification,
    FreeShipping,
    PercentOff,
)
from cava.core.planning.domain.offer import FeeCharge, Offer, OfferId, ShippingBasis, ShippingRule
from cava.core.planning.domain.plan_problem import (
    Allocation,
    CouponUse,
    PlanProblem,
    PlanSolution,
    SingleStoreSolution,
    UnfulfillableLine,
    UnfulfillableReason,
)
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId, UsefulExtraDraft
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, PlanningMode, ProductId, Quantity
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

NOW = datetime(2026, 12, 20, 14, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM = OrderGroup("Kabum")
PICHAU = OrderGroup("Pichau")
CARD = PaymentMethod.CARD
PIX = PaymentMethod.PIX


def an_offer(
    offer_id: str,
    product: str,
    group: OrderGroup,
    prices: dict[PaymentMethod, str],
    *,
    stock: int | None = None,
    per_customer_limit: int | None = None,
    seen_at: datetime = NOW,
    expected_arrival: date | None = None,
    arrival_is_estimated: bool = False,
) -> Offer:
    return Offer(
        offer_id=OfferId(offer_id),
        product_id=ProductId(product),
        order_group=group,
        condition=Condition.NEW,
        unit_prices=frozendict({method: Money.of(price) for method, price in prices.items()}),
        stock=stock,
        per_customer_limit=per_customer_limit,
        seen_at=seen_at,
        expected_arrival=expected_arrival,
        arrival_is_estimated=arrival_is_estimated,
    )


def a_shopping_list(*drafts: LineDraft) -> ShoppingList:
    result = ShoppingList.create(ShoppingListId.new(), "Ryzen split", PlanningMode.PURCHASE, drafts, NOW)
    assert isinstance(result, Ok)
    return result.value


def a_problem(shopping_list: ShoppingList, offers: list[Offer], rules: list[ShippingRule]) -> PlanProblem:
    result = PlanProblem.build(shopping_list.lines, offers, rules, planned_at=NOW)
    assert isinstance(result, Ok)
    return result.value


def allocate(line_number: int, offer_id: str, units: int, method: PaymentMethod = CARD) -> Allocation:
    return Allocation(line_number, OfferId(offer_id), method, Quantity(units))


def plan_of(shopping_list: ShoppingList, problem: PlanProblem, *allocations: Allocation) -> BuyPlan:
    return BuyPlan.from_solution(BuyPlanId.new(), shopping_list, problem, PlanSolution(allocations, True), NOW)


@pytest.fixture
def ryzen_split() -> tuple[ShoppingList, PlanProblem]:
    shopping_list = a_shopping_list(LineDraft("Ryzen 5 7600", 3, ("ryzen-5-7600",), False, ("ref-a", "ref-b")))
    offers = [
        an_offer("kabum-ryzen-5-7600", "ryzen-5-7600", KABUM, {CARD: "1049.00"}, per_customer_limit=2),
        an_offer("pichau-ryzen-5-7600", "ryzen-5-7600", PICHAU, {CARD: "1079.00"}, stock=10),
    ]
    rules = [ShippingRule(KABUM, Money.zero()), ShippingRule(PICHAU, Money.zero())]
    return shopping_list, a_problem(shopping_list, offers, rules)


def test_per_customer_limit_split_pays_3177_across_two_orders(ryzen_split: tuple[ShoppingList, PlanProblem]) -> None:
    shopping_list, problem = ryzen_split

    plan = plan_of(shopping_list, problem, allocate(1, "pichau-ryzen-5-7600", 1), allocate(1, "kabum-ryzen-5-7600", 2))

    assert plan.pay_now == Money.of("3177.00")
    assert plan.shopping_list_id == shopping_list.shopping_list_id
    assert plan.created_at == NOW
    assert [order.order_group for order in plan.source_orders] == [KABUM, PICHAU]
    assert plan.source_orders[0].items == (
        PlannedItem(
            line_number=1,
            line_label="Ryzen 5 7600",
            product_id=ProductId("ryzen-5-7600"),
            offer_id=OfferId("kabum-ryzen-5-7600"),
            payment_method=CARD,
            quantity=Quantity(2),
            unit_price=Money.of("1049.00"),
            refs=("ref-a", "ref-b"),
        ),
    )
    assert plan.source_orders[0].subtotal == Money.of("2098.00")
    assert plan.source_orders[1].total == Money.of("1079.00")


def test_two_lines_at_one_group_make_one_order_charging_shipping_once() -> None:
    shopping_list = a_shopping_list(
        LineDraft("SSD 1TB", 1, ("ssd-1tb",), False, ()), LineDraft("Cabo SATA", 1, ("cabo-sata",), False, ())
    )
    offers = [
        an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, {CARD: "280.00"}),
        an_offer("kabum-cabo-sata", "cabo-sata", KABUM, {CARD: "30.00"}),
    ]
    problem = a_problem(shopping_list, offers, [ShippingRule(KABUM, Money.of("25.00"))])

    plan = plan_of(shopping_list, problem, allocate(2, "kabum-cabo-sata", 1), allocate(1, "kabum-ssd-1tb", 1))

    assert len(plan.source_orders) == 1
    order = plan.source_orders[0]
    assert order.shipping == Money.of("25.00")
    assert [item.line_label for item in order.items] == ["SSD 1TB", "Cabo SATA"]
    assert order.subtotal == Money.of("310.00")
    assert order.total == Money.of("335.00")
    assert plan.pay_now == Money.of("335.00")


def test_orders_are_sorted_by_group_and_items_by_line_and_offer() -> None:
    shopping_list = a_shopping_list(
        LineDraft("SSD", 4, ("ssd",), False, ()), LineDraft("Cabo", 1, ("cabo",), False, ())
    )
    marketplace_seller = OrderGroup("Mercado Livre", "XYZ")
    marketplace_itself = OrderGroup("Mercado Livre")
    offers = [
        an_offer("ml-xyz-ssd", "ssd", marketplace_seller, {CARD: "10.00"}),
        an_offer("ml-ssd", "ssd", marketplace_itself, {CARD: "11.00", PIX: "10.50"}),
        an_offer("b-ml-cabo", "cabo", marketplace_itself, {CARD: "5.00"}),
        an_offer("a-ml-ssd", "ssd", marketplace_itself, {CARD: "12.00"}),
    ]
    rules = [ShippingRule(marketplace_seller, Money.of("7.00")), ShippingRule(marketplace_itself, Money.zero())]
    problem = a_problem(shopping_list, offers, rules)

    plan = plan_of(
        shopping_list,
        problem,
        allocate(2, "b-ml-cabo", 1),
        allocate(1, "ml-xyz-ssd", 1),
        allocate(1, "ml-ssd", 2),
        allocate(1, "a-ml-ssd", 1),
    )

    assert [order.order_group for order in plan.source_orders] == [marketplace_itself, marketplace_seller]
    assert [(item.line_number, item.offer_id.value, item.payment_method) for item in plan.source_orders[0].items] == [
        (1, "a-ml-ssd", CARD),
        (1, "ml-ssd", CARD),
        (2, "b-ml-cabo", CARD),
    ]
    assert plan.source_orders[1].shipping == Money.of("7.00")
    assert plan.pay_now == Money.of("56.00")


def test_unknown_line_is_rejected(ryzen_split: tuple[ShoppingList, PlanProblem]) -> None:
    shopping_list, problem = ryzen_split

    with pytest.raises(ValueError, match="unknown line 2"):
        plan_of(shopping_list, problem, allocate(1, "pichau-ryzen-5-7600", 3), allocate(2, "pichau-ryzen-5-7600", 1))


def test_unknown_offer_is_rejected(ryzen_split: tuple[ShoppingList, PlanProblem]) -> None:
    shopping_list, problem = ryzen_split

    with pytest.raises(ValueError, match="unknown offer terabyte"):
        plan_of(shopping_list, problem, allocate(1, "terabyte", 3))


def test_method_without_price_is_rejected(ryzen_split: tuple[ShoppingList, PlanProblem]) -> None:
    shopping_list, problem = ryzen_split

    with pytest.raises(ValueError, match="no pix price"):
        plan_of(shopping_list, problem, allocate(1, "pichau-ryzen-5-7600", 3, PIX))


def test_uncovered_demand_is_rejected(ryzen_split: tuple[ShoppingList, PlanProblem]) -> None:
    shopping_list, problem = ryzen_split

    with pytest.raises(ValueError, match="BR-BP-1"):
        plan_of(shopping_list, problem, allocate(1, "pichau-ryzen-5-7600", 2))


def test_offer_capacity_overrun_is_rejected(ryzen_split: tuple[ShoppingList, PlanProblem]) -> None:
    shopping_list, problem = ryzen_split

    with pytest.raises(ValueError, match="BR-BP-3"):
        plan_of(shopping_list, problem, allocate(1, "kabum-ryzen-5-7600", 3))


def test_source_order_needs_items() -> None:
    with pytest.raises(ValueError, match="no items"):
        SourceOrder(KABUM, (), Money.zero())


def test_buy_plan_ids_are_uuid7() -> None:
    assert BuyPlanId.new().value.version == 7


def test_a_solution_paying_one_order_with_two_methods_is_rejected() -> None:
    shopping_list = a_shopping_list(
        LineDraft("SSD 1TB", 1, ("ssd-1tb",), False, ()), LineDraft("Cabo SATA", 1, ("cabo-sata",), False, ())
    )
    offers = [
        an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, {CARD: "280.00", PIX: "260.00"}),
        an_offer("kabum-cabo-sata", "cabo-sata", KABUM, {CARD: "30.00"}),
    ]
    problem = a_problem(shopping_list, offers, [ShippingRule(KABUM, Money.zero())])

    with pytest.raises(ValueError, match="BR-BP-7"):
        plan_of(shopping_list, problem, allocate(1, "kabum-ssd-1tb", 1, PIX), allocate(2, "kabum-cabo-sata", 1))


def a_planned_item(offer_id: str, method: PaymentMethod) -> PlannedItem:
    return PlannedItem(1, "SSD", ProductId("ssd"), OfferId(offer_id), method, Quantity(1), Money.of("10.00"), ())


def test_source_order_cannot_mix_payment_methods() -> None:
    items = (a_planned_item("kabum-ssd", CARD), a_planned_item("kabum-ssd-pro", PIX))

    with pytest.raises(ValueError, match=r"mixes payment methods \['card', 'pix'\] \(BR-BP-7\)"):
        SourceOrder(KABUM, items, Money.zero())


def test_source_order_payment_method_is_the_one_its_items_share() -> None:
    items = (a_planned_item("kabum-ssd", PIX), a_planned_item("kabum-ssd-pro", PIX))

    assert SourceOrder(KABUM, items, Money.zero()).payment_method is PIX


ML_LOJA_A = OrderGroup("Mercado Livre", "Loja A")
ML_LOJA_B = OrderGroup("Mercado Livre", "Loja B")


def a_coupon(
    code: str,
    discount: CouponDiscount,
    group: OrderGroup = KABUM,
    *,
    minimum: str | None = None,
    eligible: tuple[str, ...] | None = None,
    stackable: bool | None = None,
    multi_use: bool = False,
    minimum_base: CouponMinimumBase = CouponMinimumBase.ELIGIBLE_ITEMS,
    verification: CouponVerification = CouponVerification.VERIFIED,
    eligibility_known: bool = True,
    cashback_provider: str | None = None,
) -> Coupon:
    return Coupon(
        CouponCode(code),
        group,
        discount,
        minimum=None if minimum is None else CouponMinimum(Money.of(minimum), minimum_base),
        eligible_products=None if eligible is None else frozenset(ProductId(product) for product in eligible),
        stackable=stackable,
        multi_use=multi_use,
        verification=verification,
        eligibility_known=eligibility_known,
        cashback_provider=cashback_provider,
    )


def percent_off(percent: str, cap: str | None = None) -> PercentOff:
    return PercentOff(Decimal(percent), None if cap is None else Money.of(cap))


def amount_off(amount: str) -> AmountOff:
    return AmountOff(Money.of(amount))


def a_coupon_problem(
    shopping_list: ShoppingList,
    offers: list[Offer],
    coupons: list[Coupon],
    *,
    shipping: str = "0.00",
    price_bases: list[CouponPriceBaseRule] | None = None,
    shipping_rules: list[ShippingRule] | None = None,
    cashback_rules: list[CashbackRule] | None = None,
) -> PlanProblem:
    groups = {offer.order_group for offer in offers}
    result = PlanProblem.build(
        shopping_list.lines,
        offers,
        shipping_rules or [ShippingRule(group, Money.of(shipping)) for group in groups],
        coupons=coupons,
        coupon_price_bases=price_bases or [],
        cashback_rules=cashback_rules or [],
        planned_at=NOW,
    )
    assert isinstance(result, Ok)
    return result.value


def plan_with_coupons(
    shopping_list: ShoppingList,
    problem: PlanProblem,
    allocations: list[Allocation],
    uses: list[tuple[OrderGroup, str]],
    optimistic_uses: list[tuple[OrderGroup, str]] | None = None,
) -> BuyPlan:
    solution = PlanSolution(
        tuple(allocations),
        True,
        coupon_uses_of(uses),
        None if optimistic_uses is None else coupon_uses_of(optimistic_uses),
    )
    return BuyPlan.from_solution(BuyPlanId.new(), shopping_list, problem, solution, NOW)


def coupon_uses_of(uses: list[tuple[OrderGroup, str]]) -> tuple[CouponUse, ...]:
    return tuple(CouponUse(group, CouponCode(code)) for group, code in uses)


def applied(code: str, discount: str) -> AppliedCoupon:
    return AppliedCoupon(CouponCode(code), Money.of(discount))


@pytest.fixture
def kabum_ssd_order() -> ShoppingList:
    return a_shopping_list(LineDraft("SSD 1TB", 1, ("ssd-1tb",), False, ()))


def kabum_ssd_at(pix_price: str) -> Offer:
    return an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, {PIX: pix_price})


def test_a_percent_coupon_is_limited_by_its_cap(kabum_ssd_order: ShoppingList) -> None:
    tatu10 = a_coupon("TATU10", percent_off("10", "100.00"), minimum="1500.00")
    problem = a_coupon_problem(kabum_ssd_order, [kabum_ssd_at("2000.00")], [tatu10])

    plan = plan_with_coupons(kabum_ssd_order, problem, [allocate(1, "kabum-ssd-1tb", 1, PIX)], [(KABUM, "TATU10")])

    assert plan.source_orders[0].coupons == (applied("TATU10", "100.00"),)
    assert plan.source_orders[0].discount == Money.of("100.00")
    assert plan.pay_now == Money.of("1900.00")


def test_the_best_of_two_non_stackable_coupons_is_the_only_one_applied(kabum_ssd_order: ShoppingList) -> None:
    coupons = [
        a_coupon("TATU10", percent_off("10", "150.00"), stackable=False),
        a_coupon("BLACK100", amount_off("100.00"), minimum="1500.00", stackable=False),
    ]
    problem = a_coupon_problem(kabum_ssd_order, [kabum_ssd_at("2000.00")], coupons)

    plan = plan_with_coupons(kabum_ssd_order, problem, [allocate(1, "kabum-ssd-1tb", 1, PIX)], [(KABUM, "TATU10")])

    assert plan.source_orders[0].coupons == (applied("TATU10", "150.00"),)
    assert plan.pay_now == Money.of("1850.00")


def test_a_fixed_coupon_discounts_at_most_its_eligible_items() -> None:
    shopping_list = a_shopping_list(
        LineDraft("Cabo SATA", 1, ("cabo-sata",), False, ()), LineDraft("SSD 1TB", 1, ("ssd-1tb",), False, ())
    )
    offers = [
        an_offer("kabum-cabo-sata", "cabo-sata", KABUM, {PIX: "150.00"}),
        an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, {PIX: "500.00"}),
    ]
    fixo200 = a_coupon("FIXO200", amount_off("200.00"), eligible=("cabo-sata",))
    problem = a_coupon_problem(shopping_list, offers, [fixo200])

    plan = plan_with_coupons(
        shopping_list,
        problem,
        [allocate(1, "kabum-cabo-sata", 1, PIX), allocate(2, "kabum-ssd-1tb", 1, PIX)],
        [(KABUM, "FIXO200")],
    )

    assert plan.source_orders[0].coupons == (applied("FIXO200", "150.00"),)
    assert plan.pay_now == Money.of("500.00")


def test_stackable_coupons_are_clamped_so_the_order_never_goes_negative(kabum_ssd_order: ShoppingList) -> None:
    coupons = [
        a_coupon("STACK2", amount_off("150.00"), stackable=True),
        a_coupon("STACK1", amount_off("150.00"), stackable=True),
    ]
    problem = a_coupon_problem(kabum_ssd_order, [kabum_ssd_at("200.00")], coupons, shipping="25.00")

    plan = plan_with_coupons(
        kabum_ssd_order,
        problem,
        [allocate(1, "kabum-ssd-1tb", 1, PIX)],
        [(KABUM, "STACK2"), (KABUM, "STACK1")],
    )

    order = plan.source_orders[0]
    assert order.coupons == (applied("STACK1", "150.00"), applied("STACK2", "50.00"))
    assert order.total == Money.of("25.00")
    assert plan.pay_now == Money.of("25.00")


def test_the_non_stackable_coupon_is_applied_before_the_stackable_ones(kabum_ssd_order: ShoppingList) -> None:
    coupons = [
        a_coupon("AAA", amount_off("150.00"), stackable=True),
        a_coupon("ZZZ", amount_off("150.00")),
    ]
    problem = a_coupon_problem(kabum_ssd_order, [kabum_ssd_at("200.00")], coupons)

    plan = plan_with_coupons(
        kabum_ssd_order, problem, [allocate(1, "kabum-ssd-1tb", 1, PIX)], [(KABUM, "AAA"), (KABUM, "ZZZ")]
    )

    assert plan.source_orders[0].coupons == (applied("ZZZ", "150.00"), applied("AAA", "50.00"))


def test_a_coupon_on_the_card_price_discounts_a_pix_paid_order(kabum_ssd_order: ShoppingList) -> None:
    offer = an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, {CARD: "1000.00", PIX: "900.00"})
    problem = a_coupon_problem(
        kabum_ssd_order,
        [offer],
        [a_coupon("TATU10", percent_off("10"))],
        price_bases=[CouponPriceBaseRule("Kabum", CouponPriceBase.CARD_PRICE)],
    )

    plan = plan_with_coupons(kabum_ssd_order, problem, [allocate(1, "kabum-ssd-1tb", 1, PIX)], [(KABUM, "TATU10")])

    assert plan.source_orders[0].coupons == (applied("TATU10", "100.00"),)
    assert plan.pay_now == Money.of("800.00")


def test_a_discount_that_rounds_to_zero_is_not_listed(kabum_ssd_order: ShoppingList) -> None:
    problem = a_coupon_problem(kabum_ssd_order, [kabum_ssd_at("4.99")], [a_coupon("TINY", percent_off("0.1"))])

    plan = plan_with_coupons(kabum_ssd_order, problem, [allocate(1, "kabum-ssd-1tb", 1, PIX)], [(KABUM, "TINY")])

    assert plan.source_orders[0].coupons == ()
    assert plan.pay_now == Money.of("4.99")


def test_a_solution_using_an_unknown_coupon_is_rejected(kabum_ssd_order: ShoppingList) -> None:
    problem = a_coupon_problem(kabum_ssd_order, [kabum_ssd_at("200.00")], [])

    with pytest.raises(ValueError, match="the solution uses unknown coupon TATU10 at Kabum"):
        plan_with_coupons(kabum_ssd_order, problem, [allocate(1, "kabum-ssd-1tb", 1, PIX)], [(KABUM, "TATU10")])


def test_a_solution_using_a_coupon_on_a_group_without_items_is_rejected(kabum_ssd_order: ShoppingList) -> None:
    offers = [kabum_ssd_at("200.00"), an_offer("pichau-ssd-1tb", "ssd-1tb", PICHAU, {PIX: "210.00"})]
    problem = a_coupon_problem(kabum_ssd_order, offers, [a_coupon("PICHAU10", amount_off("10.00"), PICHAU)])

    with pytest.raises(ValueError, match="PICHAU10 at Pichau, which has no order \\(BR-BP-9\\)"):
        plan_with_coupons(kabum_ssd_order, problem, [allocate(1, "kabum-ssd-1tb", 1, PIX)], [(PICHAU, "PICHAU10")])


def test_a_solution_using_a_coupon_below_its_minimum_is_rejected(kabum_ssd_order: ShoppingList) -> None:
    tatu10 = a_coupon("TATU10", percent_off("10", "100.00"), minimum="1500.00")
    problem = a_coupon_problem(kabum_ssd_order, [kabum_ssd_at("1400.00")], [tatu10])

    with pytest.raises(ValueError, match="coupon TATU10 at Kabum misses its minimum \\(BR-BP-9\\)"):
        plan_with_coupons(kabum_ssd_order, problem, [allocate(1, "kabum-ssd-1tb", 1, PIX)], [(KABUM, "TATU10")])


def test_a_solution_stacking_two_non_stackable_coupons_is_rejected(kabum_ssd_order: ShoppingList) -> None:
    coupons = [
        a_coupon("TATU10", percent_off("10", "150.00"), stackable=False),
        a_coupon("BLACK100", amount_off("100.00")),
    ]
    problem = a_coupon_problem(kabum_ssd_order, [kabum_ssd_at("2000.00")], coupons)

    with pytest.raises(ValueError, match="stacks \\['BLACK100', 'TATU10'\\] at Kabum \\(BR-BP-11\\)"):
        plan_with_coupons(
            kabum_ssd_order,
            problem,
            [allocate(1, "kabum-ssd-1tb", 1, PIX)],
            [(KABUM, "TATU10"), (KABUM, "BLACK100")],
        )


def meli50_split(*, multi_use: bool) -> tuple[ShoppingList, PlanProblem]:
    shopping_list = a_shopping_list(
        LineDraft("SSD 1TB", 1, ("ssd-1tb",), False, ()), LineDraft("Cabo SATA", 1, ("cabo-sata",), False, ())
    )
    offers = [
        an_offer("loja-a-ssd-1tb", "ssd-1tb", ML_LOJA_A, {PIX: "500.00"}),
        an_offer("loja-b-cabo-sata", "cabo-sata", ML_LOJA_B, {PIX: "300.00"}),
    ]
    coupons = [
        a_coupon("MELI50", amount_off("50.00"), ML_LOJA_A, multi_use=multi_use),
        a_coupon("MELI50", amount_off("50.00"), ML_LOJA_B, multi_use=multi_use),
    ]
    return shopping_list, a_coupon_problem(shopping_list, offers, coupons)


MELI50_ALLOCATIONS = [allocate(1, "loja-a-ssd-1tb", 1, PIX), allocate(2, "loja-b-cabo-sata", 1, PIX)]


def test_a_solution_using_a_single_use_code_twice_is_rejected() -> None:
    shopping_list, problem = meli50_split(multi_use=False)

    with pytest.raises(ValueError, match="single-use coupon MELI50 at Mercado Livre 2 times \\(BR-DSC-9\\)"):
        plan_with_coupons(shopping_list, problem, MELI50_ALLOCATIONS, [(ML_LOJA_A, "MELI50"), (ML_LOJA_B, "MELI50")])


def test_a_multi_use_code_can_be_used_on_several_orders() -> None:
    shopping_list, problem = meli50_split(multi_use=True)

    plan = plan_with_coupons(shopping_list, problem, MELI50_ALLOCATIONS, [(ML_LOJA_A, "MELI50"), (ML_LOJA_B, "MELI50")])

    assert [order.coupons for order in plan.source_orders] == [
        (applied("MELI50", "50.00"),),
        (applied("MELI50", "50.00"),),
    ]
    assert plan.pay_now == Money.of("700.00")


def test_a_source_order_cannot_apply_one_code_twice() -> None:
    with pytest.raises(ValueError, match="applies coupon TATU10 twice"):
        SourceOrder(
            KABUM,
            (a_planned_item("kabum-ssd", PIX),),
            Money.zero(),
            (applied("TATU10", "1.00"), applied("TATU10", "2.00")),
        )


def test_the_coupons_of_a_source_order_cannot_exceed_its_subtotal() -> None:
    with pytest.raises(ValueError, match="exceed its subtotal \\(BR-BP-10\\)"):
        SourceOrder(KABUM, (a_planned_item("kabum-ssd", PIX),), Money.zero(), (applied("TATU10", "10.01"),))


def test_the_source_order_total_is_after_its_discount() -> None:
    order = SourceOrder(
        KABUM,
        (a_planned_item("kabum-ssd", PIX),),
        Money.of("5.00"),
        (applied("TATU10", "4.00"), applied("BLACK1", "6.00")),
    )

    assert order.discount == Money.of("10.00")
    assert order.total == Money.of("5.00")


@pytest.mark.parametrize("discount", ["0.00", "-1.00"])
def test_an_applied_coupon_needs_a_positive_discount(discount: str) -> None:
    with pytest.raises(ValueError, match="positive discount"):
        applied("TATU10", discount)


KABUM_FREE_FROM_300 = ShippingRule(KABUM, Money.of("25.00"), Money.of("300.00"))


def test_an_order_reaching_the_free_shipping_threshold_ships_free() -> None:
    shopping_list = a_shopping_list(
        LineDraft("SSD 1TB", 1, ("ssd-1tb",), False, ()), LineDraft("Cabo SATA", 1, ("cabo-sata",), False, ())
    )
    offers = [
        an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, {CARD: "280.00"}),
        an_offer("kabum-cabo-sata", "cabo-sata", KABUM, {CARD: "30.00"}),
    ]
    problem = a_problem(shopping_list, offers, [KABUM_FREE_FROM_300])

    plan = plan_of(shopping_list, problem, allocate(1, "kabum-ssd-1tb", 1), allocate(2, "kabum-cabo-sata", 1))

    assert len(plan.source_orders) == 1
    assert plan.source_orders[0].shipping == Money.zero()
    assert plan.source_orders[0].total == Money.of("310.00")
    assert plan.pay_now == Money.of("310.00")


def test_an_order_below_the_free_shipping_threshold_pays_the_fee(kabum_ssd_order: ShoppingList) -> None:
    problem = a_problem(
        kabum_ssd_order, [an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, {CARD: "280.00"})], [KABUM_FREE_FROM_300]
    )

    plan = plan_of(kabum_ssd_order, problem, allocate(1, "kabum-ssd-1tb", 1))

    assert plan.source_orders[0].shipping == Money.of("25.00")
    assert plan.pay_now == Money.of("305.00")


@pytest.mark.parametrize(("method", "expected_shipping"), [(PIX, "25.00"), (CARD, "0.00")])
def test_the_free_shipping_threshold_is_checked_on_the_price_paid(
    kabum_ssd_order: ShoppingList, method: PaymentMethod, expected_shipping: str
) -> None:
    offer = an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, {PIX: "295.00", CARD: "305.00"})
    problem = a_problem(kabum_ssd_order, [offer], [KABUM_FREE_FROM_300])

    plan = plan_of(kabum_ssd_order, problem, allocate(1, "kabum-ssd-1tb", 1, method))

    assert plan.source_orders[0].shipping == Money.of(expected_shipping)


def test_the_free_shipping_threshold_is_checked_before_coupons(kabum_ssd_order: ShoppingList) -> None:
    offer = an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, {CARD: "310.00"})
    result = PlanProblem.build(
        kabum_ssd_order.lines,
        [offer],
        [KABUM_FREE_FROM_300],
        coupons=[a_coupon("FIXO20", amount_off("20.00"))],
        planned_at=NOW,
    )
    assert isinstance(result, Ok)

    plan = plan_with_coupons(kabum_ssd_order, result.value, [allocate(1, "kabum-ssd-1tb", 1)], [(KABUM, "FIXO20")])

    order = plan.source_orders[0]
    assert order.shipping == Money.zero()
    assert order.discount == Money.of("20.00")
    assert order.total == Money.of("290.00")


def test_a_solution_buying_more_than_a_line_needs_is_rejected(kabum_ssd_order: ShoppingList) -> None:
    problem = a_problem(
        kabum_ssd_order, [an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, {CARD: "280.00"})], [KABUM_FREE_FROM_300]
    )

    with pytest.raises(ValueError, match="BR-BP-19"):
        plan_of(kabum_ssd_order, problem, allocate(1, "kabum-ssd-1tb", 3))


TERABYTE = OrderGroup("Terabyte")
TERABYTE_FEE_45 = ShippingRule(TERABYTE, Money.of("45.00"))


@pytest.fixture
def terabyte_ssd_order() -> ShoppingList:
    return a_shopping_list(LineDraft("SSD 1TB", 1, ("ssd-1tb",), False, ()))


def terabyte_ssd_at(card_price: str) -> Offer:
    return an_offer("terabyte-ssd-1tb", "ssd-1tb", TERABYTE, {CARD: card_price})


def fretegratis(
    *, stackable: bool | None = True, verification: CouponVerification = CouponVerification.VERIFIED, code: str = ""
) -> Coupon:
    return a_coupon(
        code or "FRETEGRATIS",
        FreeShipping(),
        TERABYTE,
        minimum="1000.00",
        minimum_base=CouponMinimumBase.WHOLE_ORDER,
        stackable=stackable,
        verification=verification,
    )


TERABYTE_SSD = [allocate(1, "terabyte-ssd-1tb", 1)]


def test_a_free_shipping_coupon_waives_the_fee_and_stacks_with_a_percent_coupon(
    terabyte_ssd_order: ShoppingList,
) -> None:
    tera5 = a_coupon("TERA5", percent_off("5", "200.00"), TERABYTE, stackable=False)
    problem = a_coupon_problem(
        terabyte_ssd_order, [terabyte_ssd_at("1600.00")], [fretegratis(), tera5], shipping_rules=[TERABYTE_FEE_45]
    )

    plan = plan_with_coupons(
        terabyte_ssd_order, problem, TERABYTE_SSD, [(TERABYTE, "FRETEGRATIS"), (TERABYTE, "TERA5")]
    )

    order = plan.source_orders[0]
    assert order.shipping == Money.zero()
    assert order.free_shipping_coupon == CouponCode("FRETEGRATIS")
    assert order.coupons == (applied("TERA5", "80.00"),)
    assert order.total == Money.of("1520.00")
    assert plan.pay_now == Money.of("1520.00")


def test_a_solution_using_a_free_shipping_coupon_below_its_minimum_is_rejected(
    terabyte_ssd_order: ShoppingList,
) -> None:
    problem = a_coupon_problem(
        terabyte_ssd_order, [terabyte_ssd_at("900.00")], [fretegratis()], shipping_rules=[TERABYTE_FEE_45]
    )

    with pytest.raises(
        ValueError, match="FRETEGRATIS at Terabyte misses its minimum or has no eligible item \\(BR-BP-12\\)"
    ):
        plan_with_coupons(terabyte_ssd_order, problem, TERABYTE_SSD, [(TERABYTE, "FRETEGRATIS")])


def test_a_solution_using_two_free_shipping_coupons_on_one_order_is_rejected(terabyte_ssd_order: ShoppingList) -> None:
    coupons = [fretegratis(), fretegratis(code="FRETE2")]
    problem = a_coupon_problem(
        terabyte_ssd_order, [terabyte_ssd_at("1600.00")], coupons, shipping_rules=[TERABYTE_FEE_45]
    )

    with pytest.raises(ValueError, match="\\['FRETE2', 'FRETEGRATIS'\\] at Terabyte; one order uses one"):
        plan_with_coupons(terabyte_ssd_order, problem, TERABYTE_SSD, [(TERABYTE, "FRETEGRATIS"), (TERABYTE, "FRETE2")])


def test_a_free_shipping_coupon_is_not_listed_when_the_threshold_already_waives_the_fee(
    terabyte_ssd_order: ShoppingList,
) -> None:
    free_from_1000 = ShippingRule(TERABYTE, Money.of("45.00"), Money.of("1000.00"))
    problem = a_coupon_problem(
        terabyte_ssd_order, [terabyte_ssd_at("1600.00")], [fretegratis()], shipping_rules=[free_from_1000]
    )

    plan = plan_with_coupons(terabyte_ssd_order, problem, TERABYTE_SSD, [(TERABYTE, "FRETEGRATIS")])

    assert plan.source_orders[0].shipping == Money.zero()
    assert plan.source_orders[0].free_shipping_coupon is None
    assert plan.pay_now == Money.of("1600.00")


def test_a_free_shipping_coupon_on_a_group_without_a_fee_is_not_listed(terabyte_ssd_order: ShoppingList) -> None:
    problem = a_coupon_problem(terabyte_ssd_order, [terabyte_ssd_at("1600.00")], [fretegratis()])

    plan = plan_with_coupons(terabyte_ssd_order, problem, TERABYTE_SSD, [(TERABYTE, "FRETEGRATIS")])

    assert plan.source_orders[0].free_shipping_coupon is None
    assert plan.source_orders[0].shipping == Money.zero()


def test_a_non_stackable_free_shipping_coupon_cannot_join_a_non_stackable_discount_coupon(
    terabyte_ssd_order: ShoppingList,
) -> None:
    tera5 = a_coupon("TERA5", percent_off("5", "200.00"), TERABYTE, stackable=False)
    problem = a_coupon_problem(
        terabyte_ssd_order,
        [terabyte_ssd_at("1600.00")],
        [fretegratis(stackable=False), tera5],
        shipping_rules=[TERABYTE_FEE_45],
    )

    with pytest.raises(ValueError, match="stacks \\['FRETEGRATIS', 'TERA5'\\] at Terabyte \\(BR-BP-11\\)"):
        plan_with_coupons(terabyte_ssd_order, problem, TERABYTE_SSD, [(TERABYTE, "FRETEGRATIS"), (TERABYTE, "TERA5")])


def test_a_solution_counting_an_unverified_coupon_in_the_primary_total_is_rejected(
    kabum_ssd_order: ShoppingList,
) -> None:
    tatu10 = a_coupon("TATU10", amount_off("150.00"), verification=CouponVerification.UNVERIFIED)
    problem = a_coupon_problem(kabum_ssd_order, [kabum_ssd_at("2000.00")], [tatu10])

    with pytest.raises(ValueError, match="unverified coupon TATU10 at Kabum in the primary total \\(BR-BP-13\\)"):
        plan_with_coupons(kabum_ssd_order, problem, [allocate(1, "kabum-ssd-1tb", 1, PIX)], [(KABUM, "TATU10")])


def test_a_solution_counting_a_coupon_with_unknown_eligibility_in_the_primary_total_is_rejected(
    kabum_ssd_order: ShoppingList,
) -> None:
    tatu10 = a_coupon("TATU10", amount_off("150.00"), eligibility_known=False)
    problem = a_coupon_problem(kabum_ssd_order, [kabum_ssd_at("2000.00")], [tatu10])

    with pytest.raises(ValueError, match="BR-BP-13"):
        plan_with_coupons(kabum_ssd_order, problem, [allocate(1, "kabum-ssd-1tb", 1, PIX)], [(KABUM, "TATU10")])


def kabum_and_pichau_with_coupons() -> tuple[ShoppingList, PlanProblem]:
    shopping_list = a_shopping_list(
        LineDraft("SSD 1TB", 1, ("ssd-1tb",), False, ()), LineDraft("Cabo SATA", 1, ("cabo-sata",), False, ())
    )
    offers = [
        an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, {PIX: "2000.00"}),
        an_offer("pichau-cabo-sata", "cabo-sata", PICHAU, {PIX: "1200.00"}),
    ]
    coupons = [
        a_coupon("TATU10", amount_off("150.00")),
        a_coupon("PICH5", amount_off("60.00"), PICHAU, verification=CouponVerification.UNVERIFIED),
    ]
    return shopping_list, a_coupon_problem(shopping_list, offers, coupons)


KABUM_AND_PICHAU = [allocate(1, "kabum-ssd-1tb", 1, PIX), allocate(2, "pichau-cabo-sata", 1, PIX)]


def test_the_primary_total_counts_verified_coupons_and_the_optimistic_one_every_coupon() -> None:
    shopping_list, problem = kabum_and_pichau_with_coupons()

    plan = plan_with_coupons(
        shopping_list, problem, KABUM_AND_PICHAU, [(KABUM, "TATU10")], [(KABUM, "TATU10"), (PICHAU, "PICH5")]
    )

    kabum_order, pichau_order = plan.source_orders
    assert plan.pay_now == Money.of("3050.00")
    assert plan.optimistic_pay_now == Money.of("2990.00")
    assert kabum_order.optimistic_outcome is None
    assert kabum_order.optimistic.coupons == (applied("TATU10", "150.00"),)
    assert pichau_order.coupons == ()
    assert pichau_order.optimistic.coupons == (applied("PICH5", "60.00"),)
    assert pichau_order.optimistic_total == Money.of("1140.00")


def test_without_an_optimistic_choice_both_totals_are_equal() -> None:
    shopping_list, problem = kabum_and_pichau_with_coupons()

    plan = plan_with_coupons(shopping_list, problem, KABUM_AND_PICHAU, [(KABUM, "TATU10")])

    assert all(order.optimistic_outcome is None for order in plan.source_orders)
    assert plan.optimistic_pay_now == plan.pay_now == Money.of("3050.00")


def test_an_optimistic_choice_worse_than_the_primary_one_falls_back_to_the_primary_figures() -> None:
    shopping_list, problem = kabum_and_pichau_with_coupons()

    plan = plan_with_coupons(shopping_list, problem, KABUM_AND_PICHAU, [(KABUM, "TATU10")], [])

    assert all(order.optimistic_outcome is None for order in plan.source_orders)
    assert plan.optimistic_pay_now == Money.of("3050.00")


def test_an_unverified_free_shipping_coupon_waives_the_fee_only_in_the_optimistic_total(
    terabyte_ssd_order: ShoppingList,
) -> None:
    problem = a_coupon_problem(
        terabyte_ssd_order,
        [terabyte_ssd_at("1600.00")],
        [fretegratis(verification=CouponVerification.UNVERIFIED)],
        shipping_rules=[TERABYTE_FEE_45],
    )

    plan = plan_with_coupons(terabyte_ssd_order, problem, TERABYTE_SSD, [], [(TERABYTE, "FRETEGRATIS")])

    order = plan.source_orders[0]
    assert order.shipping == Money.of("45.00")
    assert order.free_shipping_coupon is None
    assert order.optimistic.shipping == Money.zero()
    assert order.optimistic.free_shipping_coupon == CouponCode("FRETEGRATIS")
    assert plan.pay_now == Money.of("1645.00")
    assert plan.optimistic_pay_now == Money.of("1600.00")


PIX_ITEM = (a_planned_item("kabum-ssd", PIX),)


def test_a_source_order_cannot_use_a_free_shipping_coupon_and_charge_shipping() -> None:
    with pytest.raises(
        ValueError, match=r"the order at Kabum uses free-shipping coupon FRETEGRATIS but charges shipping 5\.00 BRL"
    ):
        SourceOrder(KABUM, PIX_ITEM, Money.of("5.00"), (), CouponCode("FRETEGRATIS"))


def test_the_optimistic_outcome_cannot_use_a_free_shipping_coupon_and_charge_shipping() -> None:
    outcome = CouponOutcome(Money.of("5.00"), (), CouponCode("FRETEGRATIS"))

    with pytest.raises(ValueError, match="the optimistic outcome of the order at Kabum uses free-shipping coupon"):
        SourceOrder(KABUM, PIX_ITEM, Money.of("5.00"), optimistic_outcome=outcome)


def test_a_source_order_cannot_use_one_code_as_discount_and_free_shipping_coupon() -> None:
    with pytest.raises(ValueError, match="applies coupon TATU10 twice"):
        SourceOrder(KABUM, PIX_ITEM, Money.zero(), (applied("TATU10", "1.00"),), CouponCode("TATU10"))


def test_the_optimistic_coupons_cannot_apply_one_code_twice() -> None:
    outcome = CouponOutcome(Money.zero(), (applied("TATU10", "1.00"),), CouponCode("TATU10"))

    with pytest.raises(ValueError, match="the optimistic coupons of the order at Kabum apply coupon TATU10 twice"):
        SourceOrder(KABUM, PIX_ITEM, Money.zero(), optimistic_outcome=outcome)


def test_the_optimistic_real_total_cannot_exceed_the_real_total() -> None:
    with pytest.raises(
        ValueError, match="the optimistic real total of the order at Kabum exceeds its real total \\(BR-BP-13\\)"
    ):
        SourceOrder(
            KABUM, PIX_ITEM, Money.zero(), (applied("TATU10", "4.00"),), optimistic_outcome=CouponOutcome(Money.zero())
        )


def test_the_optimistic_coupons_cannot_exceed_the_subtotal() -> None:
    outcome = CouponOutcome(Money.zero(), (applied("TATU10", "10.01"),))

    with pytest.raises(
        ValueError, match="the optimistic coupons of the order at Kabum exceed its subtotal \\(BR-BP-10\\)"
    ):
        SourceOrder(KABUM, PIX_ITEM, Money.zero(), optimistic_outcome=outcome)


def test_an_optimistic_outcome_equal_to_the_primary_figures_is_normalized_away() -> None:
    coupons = (applied("TATU10", "4.00"),)

    order = SourceOrder(
        KABUM, PIX_ITEM, Money.of("5.00"), coupons, optimistic_outcome=CouponOutcome(Money.of("5.00"), coupons)
    )

    assert order.optimistic_outcome is None
    assert order == SourceOrder(KABUM, PIX_ITEM, Money.of("5.00"), coupons)
    assert order.optimistic == CouponOutcome(Money.of("5.00"), coupons)
    assert order.optimistic_total == order.total == Money.of("11.00")


def meliuz(
    source: str = "Kabum",
    percent: str = "3",
    *,
    cap: str | None = "50.00",
    minimum: str | None = "500.00",
    void_with_outside_coupons: bool = False,
) -> CashbackRule:
    return CashbackRule(
        source,
        "Méliuz",
        CashbackKind.PORTAL,
        Decimal(percent),
        cap=None if cap is None else Money.of(cap),
        minimum=None if minimum is None else Money.of(minimum),
        void_with_outside_coupons=void_with_outside_coupons,
    )


def earned(amount: str, provider: str = "Méliuz", kind: CashbackKind = CashbackKind.PORTAL) -> EarnedCashback:
    return EarnedCashback(provider, kind, Money.of(amount))


KABUM_SSD_PIX = [allocate(1, "kabum-ssd-1tb", 1, PIX)]


def test_cashback_is_capped_and_lowers_the_real_total_not_pay_now(kabum_ssd_order: ShoppingList) -> None:
    cupom100 = a_coupon("CUPOM100", amount_off("100.00"))
    problem = a_coupon_problem(kabum_ssd_order, [kabum_ssd_at("2000.00")], [cupom100], cashback_rules=[meliuz()])

    plan = plan_with_coupons(kabum_ssd_order, problem, KABUM_SSD_PIX, [(KABUM, "CUPOM100")])

    order = plan.source_orders[0]
    assert order.earned_cashback == (earned("50.00"),)
    assert order.cashback == Money.of("50.00")
    assert order.real_total == Money.of("1850.00")
    assert (plan.pay_now, plan.cashback, plan.real_total) == (
        Money.of("1900.00"),
        Money.of("50.00"),
        Money.of("1850.00"),
    )


def test_shipping_is_not_part_of_the_cashback_base(terabyte_ssd_order: ShoppingList) -> None:
    rule = meliuz("Terabyte", cap=None)
    problem = a_coupon_problem(
        terabyte_ssd_order, [terabyte_ssd_at("1600.00")], [], shipping_rules=[TERABYTE_FEE_45], cashback_rules=[rule]
    )

    plan = plan_with_coupons(terabyte_ssd_order, problem, TERABYTE_SSD, [])

    order = plan.source_orders[0]
    assert order.total == Money.of("1645.00")
    assert order.earned_cashback == (earned("48.00"),)
    assert plan.real_total == Money.of("1597.00")


def test_a_free_shipping_coupon_from_outside_that_waives_a_fee_voids_a_void_rule(
    terabyte_ssd_order: ShoppingList,
) -> None:
    rule = meliuz("Terabyte", cap=None, void_with_outside_coupons=True)
    problem = a_coupon_problem(
        terabyte_ssd_order,
        [terabyte_ssd_at("1600.00")],
        [fretegratis()],
        shipping_rules=[TERABYTE_FEE_45],
        cashback_rules=[rule],
    )

    plan = plan_with_coupons(terabyte_ssd_order, problem, TERABYTE_SSD, [(TERABYTE, "FRETEGRATIS")])

    assert plan.source_orders[0].free_shipping_coupon == CouponCode("FRETEGRATIS")
    assert plan.source_orders[0].earned_cashback == ()
    assert plan.real_total == plan.pay_now == Money.of("1600.00")


def test_a_free_shipping_coupon_that_waives_nothing_does_not_void(terabyte_ssd_order: ShoppingList) -> None:
    rule = meliuz("Terabyte", cap=None, void_with_outside_coupons=True)
    free_from_1000 = ShippingRule(TERABYTE, Money.of("45.00"), Money.of("1000.00"))
    problem = a_coupon_problem(
        terabyte_ssd_order,
        [terabyte_ssd_at("1600.00")],
        [fretegratis()],
        shipping_rules=[free_from_1000],
        cashback_rules=[rule],
    )

    plan = plan_with_coupons(terabyte_ssd_order, problem, TERABYTE_SSD, [(TERABYTE, "FRETEGRATIS")])

    assert plan.source_orders[0].free_shipping_coupon is None
    assert plan.source_orders[0].earned_cashback == (earned("48.00"),)


def test_the_optimistic_outcome_earns_its_own_cashback(kabum_ssd_order: ShoppingList) -> None:
    tatu100 = a_coupon("TATU100", amount_off("100.00"), verification=CouponVerification.UNVERIFIED)
    problem = a_coupon_problem(kabum_ssd_order, [kabum_ssd_at("2000.00")], [tatu100], cashback_rules=[meliuz(cap=None)])

    plan = plan_with_coupons(kabum_ssd_order, problem, KABUM_SSD_PIX, [], [(KABUM, "TATU100")])

    order = plan.source_orders[0]
    assert order.earned_cashback == (earned("60.00"),)
    assert order.optimistic.earned_cashback == (earned("57.00"),)
    assert order.optimistic_real_total == Money.of("1843.00")
    assert (plan.optimistic_pay_now, plan.optimistic_cashback, plan.optimistic_real_total) == (
        Money.of("1900.00"),
        Money.of("57.00"),
        Money.of("1843.00"),
    )


def test_an_optimistic_coupon_voiding_more_cashback_than_it_saves_falls_back_to_the_primary_figures(
    kabum_ssd_order: ShoppingList,
) -> None:
    tatu30 = a_coupon("TATU30", amount_off("30.00"), verification=CouponVerification.UNVERIFIED)
    rule = meliuz(void_with_outside_coupons=True)
    problem = a_coupon_problem(kabum_ssd_order, [kabum_ssd_at("2000.00")], [tatu30], cashback_rules=[rule])

    plan = plan_with_coupons(kabum_ssd_order, problem, KABUM_SSD_PIX, [], [(KABUM, "TATU30")])

    order = plan.source_orders[0]
    assert order.optimistic_outcome is None
    assert plan.optimistic_pay_now == plan.pay_now == Money.of("2000.00")
    assert plan.optimistic_real_total == plan.real_total == Money.of("1950.00")


def test_an_optimistic_pay_now_above_pay_now_is_kept_when_its_real_total_is_lower(
    kabum_ssd_order: ShoppingList,
) -> None:
    tatu30 = a_coupon("TATU30", amount_off("30.00"), stackable=False)
    meliuz20 = a_coupon(
        "MELIUZ20",
        amount_off("20.00"),
        stackable=False,
        verification=CouponVerification.UNVERIFIED,
        cashback_provider="Méliuz",
    )
    rule = meliuz(void_with_outside_coupons=True)
    problem = a_coupon_problem(kabum_ssd_order, [kabum_ssd_at("2000.00")], [tatu30, meliuz20], cashback_rules=[rule])

    plan = plan_with_coupons(kabum_ssd_order, problem, KABUM_SSD_PIX, [(KABUM, "TATU30")], [(KABUM, "MELIUZ20")])

    order = plan.source_orders[0]
    assert order.optimistic_outcome is not None
    assert (plan.pay_now, plan.cashback, plan.real_total) == (Money.of("1970.00"), Money.zero(), Money.of("1970.00"))
    assert (plan.optimistic_pay_now, plan.optimistic_cashback, plan.optimistic_real_total) == (
        Money.of("1980.00"),
        Money.of("50.00"),
        Money.of("1930.00"),
    )


def test_the_plan_sums_the_cashback_of_its_orders() -> None:
    shopping_list, _ = kabum_and_pichau_with_coupons()
    offers = [
        an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, {PIX: "2000.00"}),
        an_offer("pichau-cabo-sata", "cabo-sata", PICHAU, {PIX: "1200.00"}),
    ]
    rules = [meliuz(), meliuz("Pichau", "2", cap=None)]
    problem = a_coupon_problem(shopping_list, offers, [], cashback_rules=rules)

    plan = plan_with_coupons(shopping_list, problem, KABUM_AND_PICHAU, [])

    assert [order.cashback for order in plan.source_orders] == [Money.of("50.00"), Money.of("24.00")]
    assert plan.cashback == plan.optimistic_cashback == Money.of("74.00")
    assert plan.real_total == plan.optimistic_real_total == Money.of("3126.00")


@pytest.mark.parametrize(
    ("earned_cashback", "message"),
    [
        ((earned("1.00"), earned("2.00")), "the order at Kabum earns cashback from Méliuz twice"),
        (
            (earned("1.00"), earned("2.00", "Cuponomia")),
            "the order at Kabum earns cashback from portals \\['Cuponomia', 'Méliuz'\\]; one order uses one portal",
        ),
        (
            (
                earned("1.00", "Kabum", CashbackKind.SOURCE_PROGRAM),
                earned("1.00", "Kabum Club", CashbackKind.SOURCE_PROGRAM),
            ),
            "the order at Kabum earns cashback from own programs",
        ),
        (
            (earned("6.01"),),
            "the order at Kabum cashback from Méliuz exceeds what its items cost after coupons \\(BR-DSC-11\\)",
        ),
    ],
)
def test_source_order_cashback_invariants(earned_cashback: tuple[EarnedCashback, ...], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        SourceOrder(KABUM, PIX_ITEM, Money.zero(), (applied("TATU10", "4.00"),), earned_cashback=earned_cashback)


def test_the_optimistic_cashback_is_checked_against_the_optimistic_discount() -> None:
    outcome = CouponOutcome(Money.zero(), (applied("TATU10", "4.00"),), earned_cashback=(earned("6.01"),))

    with pytest.raises(ValueError, match="the optimistic outcome of the order at Kabum cashback from Méliuz exceeds"):
        SourceOrder(KABUM, PIX_ITEM, Money.zero(), optimistic_outcome=outcome)


def test_the_optimistic_real_total_counts_the_cashback() -> None:
    with pytest.raises(ValueError, match="optimistic real total"):
        SourceOrder(
            KABUM,
            PIX_ITEM,
            Money.zero(),
            earned_cashback=(earned("5.00"),),
            optimistic_outcome=CouponOutcome(Money.zero()),
        )


def test_an_optimistic_outcome_equal_to_the_primary_figures_with_cashback_is_normalized_away() -> None:
    cashback = (earned("3.00"),)

    order = SourceOrder(
        KABUM,
        PIX_ITEM,
        Money.zero(),
        earned_cashback=cashback,
        optimistic_outcome=CouponOutcome(Money.zero(), earned_cashback=cashback),
    )

    assert order.optimistic_outcome is None
    assert order.optimistic.cashback == order.cashback == Money.of("3.00")
    assert order.optimistic_real_total == order.real_total == Money.of("7.00")


def test_an_optimistic_outcome_differing_only_in_cashback_is_kept() -> None:
    outcome = CouponOutcome(Money.zero(), earned_cashback=(earned("4.00"),))

    order = SourceOrder(KABUM, PIX_ITEM, Money.zero(), earned_cashback=(earned("3.00"),), optimistic_outcome=outcome)

    assert order.optimistic_outcome == outcome
    assert order.optimistic_real_total == Money.of("6.00")


def a_list_with_extras(*useful_extras: UsefulExtraDraft, lines: tuple[LineDraft, ...]) -> ShoppingList:
    result = ShoppingList.create(
        ShoppingListId.new(), "Extras", PlanningMode.PURCHASE, lines, NOW, useful_extras=useful_extras
    )
    assert isinstance(result, Ok)
    return result.value


def an_extras_problem(
    shopping_list: ShoppingList,
    offers: list[Offer],
    rules: list[ShippingRule],
    *,
    coupons: tuple[Coupon, ...] = (),
    cashback_rules: tuple[CashbackRule, ...] = (),
) -> PlanProblem:
    result = PlanProblem.build(
        shopping_list.lines,
        offers,
        rules,
        coupons=coupons,
        cashback_rules=cashback_rules,
        planned_at=NOW,
        useful_extras=shopping_list.useful_extras,
    )
    assert isinstance(result, Ok)
    return result.value


def allocate_extra(offer_id: str, units: int = 1, method: PaymentMethod = CARD) -> Allocation:
    return Allocation(None, OfferId(offer_id), method, Quantity(units))


def an_extra(
    line_number: int | None,
    label: str,
    product: str,
    offer_id: str,
    unit_price: str,
    *,
    units: int = 1,
    method: PaymentMethod = CARD,
) -> ExtraItem:
    return ExtraItem(
        line_number, label, ProductId(product), OfferId(offer_id), method, Quantity(units), Money.of(unit_price)
    )


PASTA_DRAFT = UsefulExtraDraft("Pasta térmica", ("pasta", "pasta-pro"))
SSD_DRAFT = LineDraft("SSD 1TB", 1, ("ssd-1tb",), False, ("ref-ssd",))


@pytest.fixture
def ssd_and_pasta() -> tuple[ShoppingList, PlanProblem]:
    shopping_list = a_list_with_extras(PASTA_DRAFT, lines=(SSD_DRAFT,))
    offers = [
        an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, {CARD: "480.00", PIX: "470.00"}),
        an_offer("kabum-pasta", "pasta", KABUM, {CARD: "25.00", PIX: "24.00"}),
        an_offer("kabum-pasta-pro", "pasta-pro", KABUM, {CARD: "45.00"}),
    ]
    return shopping_list, an_extras_problem(shopping_list, offers, [ShippingRule(KABUM, Money.zero())])


def test_an_extra_unit_is_split_from_the_needed_units_and_has_no_refs() -> None:
    shopping_list = a_shopping_list(LineDraft("Fan", 2, ("fan",), False, ("pc-1", "pc-2")))
    rule = ShippingRule(KABUM, Money.of("30.00"), Money.of("60.00"))
    problem = a_problem(shopping_list, [an_offer("kabum-fan", "fan", KABUM, {CARD: "20.00"})], [rule])

    plan = plan_of(shopping_list, problem, allocate(1, "kabum-fan", 3))

    [order] = plan.source_orders
    [item] = order.items
    assert (item.quantity, item.refs) == (Quantity(2), ("pc-1", "pc-2"))
    assert order.extras == (an_extra(1, "Fan", "fan", "kabum-fan", "20.00"),)
    assert not hasattr(order.extras[0], "refs")
    assert (order.subtotal, order.shipping, plan.real_total) == (Money.of("60.00"), Money.zero(), Money.of("60.00"))


def test_the_cheapest_units_of_a_line_over_two_offers_are_the_needed_ones() -> None:
    shopping_list = a_shopping_list(LineDraft("Fan", 2, ("fan",), False, ("pc-1",)))
    offers = [
        an_offer("kabum-fan", "fan", KABUM, {CARD: "25.00"}),
        an_offer("pichau-fan", "fan", PICHAU, {CARD: "20.00"}),
    ]
    rules = [ShippingRule(KABUM, Money.zero()), ShippingRule(PICHAU, Money.zero())]
    problem = a_problem(shopping_list, offers, rules)

    plan = plan_of(shopping_list, problem, allocate(1, "kabum-fan", 2), allocate(1, "pichau-fan", 1))

    kabum, pichau = plan.source_orders
    assert [(item.offer_id.value, item.quantity) for item in kabum.items] == [("kabum-fan", Quantity(1))]
    assert kabum.extras == (an_extra(1, "Fan", "fan", "kabum-fan", "25.00"),)
    assert [(item.offer_id.value, item.quantity) for item in pichau.items] == [("pichau-fan", Quantity(1))]
    assert pichau.extras == ()
    assert plan.pay_now == Money.of("70.00")


def test_equally_priced_units_are_split_by_offer_id() -> None:
    shopping_list = a_shopping_list(LineDraft("Fan", 1, ("fan", "fan-b"), False, ()))
    offers = [
        an_offer("kabum-b", "fan-b", KABUM, {CARD: "20.00"}),
        an_offer("kabum-a", "fan", KABUM, {CARD: "20.00"}),
    ]
    problem = a_problem(shopping_list, offers, [ShippingRule(KABUM, Money.zero())])

    [order] = plan_of(shopping_list, problem, allocate(1, "kabum-b", 1), allocate(1, "kabum-a", 1)).source_orders

    assert [item.offer_id.value for item in order.items] == ["kabum-a"]
    assert order.extras == (an_extra(1, "Fan", "fan-b", "kabum-b", "20.00"),)


def test_extras_are_sorted_by_line_with_the_useful_extras_last() -> None:
    shopping_list = a_list_with_extras(
        PASTA_DRAFT,
        lines=(LineDraft("SSD", 1, ("ssd",), False, ()), LineDraft("Fan", 1, ("fan",), False, ())),
    )
    offers = [
        an_offer("a-pasta", "pasta", KABUM, {CARD: "25.00"}),
        an_offer("b-fan", "fan", KABUM, {CARD: "20.00"}),
        an_offer("c-ssd", "ssd", KABUM, {CARD: "300.00"}),
    ]
    problem = an_extras_problem(shopping_list, offers, [ShippingRule(KABUM, Money.zero())])

    [order] = plan_of(
        shopping_list, problem, allocate_extra("a-pasta"), allocate(2, "b-fan", 2), allocate(1, "c-ssd", 2)
    ).source_orders

    assert [(extra.line_number, extra.label) for extra in order.extras] == [
        (1, "SSD"),
        (2, "Fan"),
        (None, "Pasta térmica"),
    ]


def test_the_order_figures_include_the_extras() -> None:
    shopping_list = a_list_with_extras(PASTA_DRAFT, lines=(SSD_DRAFT,))
    offers = [
        an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, {CARD: "480.00"}),
        an_offer("kabum-pasta", "pasta", KABUM, {CARD: "25.00"}),
    ]
    problem = an_extras_problem(
        shopping_list,
        offers,
        [ShippingRule(KABUM, Money.of("30.00"), Money.of("500.00"))],
        coupons=(a_coupon("TATU10", percent_off("10"), minimum="500.00"),),
        cashback_rules=(CashbackRule("Kabum", "Méliuz", CashbackKind.PORTAL, Decimal(10), minimum=Money.of("500.00")),),
    )

    plan = plan_with_coupons(
        shopping_list, problem, [allocate(1, "kabum-ssd-1tb", 1), allocate_extra("kabum-pasta")], [(KABUM, "TATU10")]
    )

    [order] = plan.source_orders
    assert order.subtotal == Money.of("505.00")
    assert order.shipping == Money.zero()
    assert order.coupons == (applied("TATU10", "50.50"),)
    assert (order.total, order.cashback, order.real_total) == (
        Money.of("454.50"),
        Money.of("45.45"),
        Money.of("409.05"),
    )


def test_a_solution_paying_an_extra_with_another_method_is_rejected(
    ssd_and_pasta: tuple[ShoppingList, PlanProblem],
) -> None:
    shopping_list, problem = ssd_and_pasta

    with pytest.raises(ValueError, match="BR-BP-7"):
        plan_of(shopping_list, problem, allocate(1, "kabum-ssd-1tb", 1, PIX), allocate_extra("kabum-pasta"))


def test_a_source_order_cannot_pay_its_extras_with_another_method() -> None:
    extra = an_extra(None, "Pasta térmica", "pasta", "kabum-pasta", "25.00", method=PIX)

    with pytest.raises(ValueError, match="BR-BP-7"):
        SourceOrder(KABUM, (a_planned_item("kabum-ssd", CARD),), Money.zero(), extras=(extra,))


def test_a_source_order_may_hold_only_extras() -> None:
    extra = an_extra(None, "Pasta térmica", "pasta", "kabum-pasta", "25.00", method=PIX)

    order = SourceOrder(KABUM, (), Money.of("10.00"), extras=(extra,))

    assert (order.payment_method, order.subtotal, order.total) == (PIX, Money.of("25.00"), Money.of("35.00"))


@pytest.mark.parametrize(
    "extra_allocations",
    [
        (allocate_extra("kabum-pasta", 2),),
        (allocate_extra("kabum-pasta"), allocate_extra("kabum-pasta-pro")),
        (allocate_extra("kabum-ssd-1tb"),),
    ],
    ids=["two units of one offer", "two products of one entry", "a line offer as useful extra"],
)
def test_a_solution_with_too_many_or_unknown_useful_extras_is_rejected(
    ssd_and_pasta: tuple[ShoppingList, PlanProblem], extra_allocations: tuple[Allocation, ...]
) -> None:
    shopping_list, problem = ssd_and_pasta

    with pytest.raises(ValueError, match="BR-BP-19"):
        plan_of(shopping_list, problem, allocate(1, "kabum-ssd-1tb", 1), *extra_allocations)


def test_a_solution_with_an_extra_of_an_unknown_offer_is_rejected(
    ssd_and_pasta: tuple[ShoppingList, PlanProblem],
) -> None:
    shopping_list, problem = ssd_and_pasta

    with pytest.raises(ValueError, match="unknown offer kabum-cabo"):
        plan_of(shopping_list, problem, allocate(1, "kabum-ssd-1tb", 1), allocate_extra("kabum-cabo"))


def test_a_solution_buying_an_extra_unit_of_a_line_with_cap_zero_is_rejected() -> None:
    shopping_list = a_shopping_list(LineDraft("Fan", 2, ("fan",), False, (), 0))
    offers = [an_offer("kabum-fan", "fan", KABUM, {CARD: "20.00"})]
    problem = a_problem(shopping_list, offers, [ShippingRule(KABUM, Money.zero())])

    with pytest.raises(ValueError, match="BR-BP-19"):
        plan_of(shopping_list, problem, allocate(1, "kabum-fan", 3))


def test_the_offer_limit_covers_needed_and_extra_units() -> None:
    shopping_list = a_shopping_list(LineDraft("Fan", 2, ("fan",), False, ()))
    offers = [an_offer("kabum-fan", "fan", KABUM, {CARD: "20.00"}, stock=2)]
    problem = a_problem(shopping_list, offers, [ShippingRule(KABUM, Money.zero())])

    with pytest.raises(ValueError, match="BR-BP-3"):
        plan_of(shopping_list, problem, allocate(1, "kabum-fan", 3))


def test_extras_never_stand_in_for_missing_demand(ssd_and_pasta: tuple[ShoppingList, PlanProblem]) -> None:
    shopping_list, problem = ssd_and_pasta

    with pytest.raises(ValueError, match="BR-BP-1\\)"):
        plan_of(shopping_list, problem, allocate_extra("kabum-pasta"))


EIGHT, NINE = NOW.replace(hour=8), NOW.replace(hour=9)
YESTERDAY_AT_NINE = NINE - timedelta(days=1)
FREE_AT_BOTH = [ShippingRule(KABUM, Money.zero()), ShippingRule(PICHAU, Money.zero())]


def a_stale_problem(shopping_list: ShoppingList, offers: list[Offer], failing: tuple[str, ...] = ()) -> PlanProblem:
    result = PlanProblem.build(
        shopping_list.lines,
        offers,
        FREE_AT_BOTH,
        planned_at=NOW,
        useful_extras=shopping_list.useful_extras,
        failing_sources=frozenset(failing),
        include_stale=True,
    )
    assert isinstance(result, Ok)
    return result.value


def test_the_data_as_of_is_the_oldest_seen_at_among_the_bought_offers() -> None:
    shopping_list = a_shopping_list(SSD_DRAFT, LineDraft("Fan", 1, ("fan",), False, ()))
    offers = [
        an_offer("kabum-ssd", "ssd-1tb", KABUM, {CARD: "480.00"}, seen_at=NINE),
        an_offer("pichau-fan", "fan", PICHAU, {CARD: "20.00"}, seen_at=EIGHT),
        an_offer("kabum-fan", "fan", KABUM, {CARD: "30.00"}, seen_at=EIGHT - timedelta(hours=1)),
    ]
    problem = a_problem(shopping_list, offers, FREE_AT_BOTH)

    plan = plan_of(shopping_list, problem, allocate(1, "kabum-ssd", 1), allocate(2, "pichau-fan", 1))

    assert (plan.data_as_of, plan.uses_stale_data) == (EIGHT, False)


def test_the_data_as_of_compares_instants_not_wall_clocks() -> None:
    shopping_list = a_shopping_list(SSD_DRAFT, LineDraft("Fan", 1, ("fan",), False, ()))
    ten_in_utc_plus_9 = datetime(2026, 12, 20, 10, 0, tzinfo=timezone(timedelta(hours=9)))
    offers = [
        an_offer("kabum-ssd", "ssd-1tb", KABUM, {CARD: "480.00"}, seen_at=EIGHT),
        an_offer("kabum-fan", "fan", KABUM, {CARD: "20.00"}, seen_at=ten_in_utc_plus_9),
    ]
    problem = a_problem(shopping_list, offers, FREE_AT_BOTH)

    plan = plan_of(shopping_list, problem, allocate(1, "kabum-ssd", 1), allocate(2, "kabum-fan", 1))

    assert plan.data_as_of == ten_in_utc_plus_9


@pytest.mark.parametrize(
    ("bought", "expected_as_of", "uses_stale_data"),
    [("pichau-ssd", YESTERDAY_AT_NINE, True), ("kabum-ssd", NINE, False)],
    ids=["buys the stale offer", "buys the fresh offer"],
)
def test_the_plan_is_flagged_only_when_it_buys_a_stale_offer(
    bought: str, expected_as_of: datetime, uses_stale_data: bool
) -> None:
    shopping_list = a_shopping_list(SSD_DRAFT)
    offers = [
        an_offer("kabum-ssd", "ssd-1tb", KABUM, {CARD: "480.00"}, seen_at=NINE),
        an_offer("pichau-ssd", "ssd-1tb", PICHAU, {CARD: "300.00"}, seen_at=YESTERDAY_AT_NINE),
    ]

    plan = plan_of(shopping_list, a_stale_problem(shopping_list, offers), allocate(1, bought, 1))

    assert (plan.data_as_of, plan.uses_stale_data) == (expected_as_of, uses_stale_data)


def test_buying_a_recent_offer_of_a_failing_source_flags_the_plan() -> None:
    shopping_list = a_shopping_list(SSD_DRAFT)
    offers = [an_offer("pichau-ssd", "ssd-1tb", PICHAU, {CARD: "300.00"}, seen_at=NINE)]
    problem = a_stale_problem(shopping_list, offers, failing=("Pichau",))

    plan = plan_of(shopping_list, problem, allocate(1, "pichau-ssd", 1))

    assert (plan.data_as_of, plan.uses_stale_data) == (NINE, True)


def test_a_stale_offer_bought_only_as_an_extra_flags_the_plan_and_sets_its_as_of() -> None:
    shopping_list = a_list_with_extras(PASTA_DRAFT, lines=(SSD_DRAFT,))
    offers = [
        an_offer("kabum-ssd", "ssd-1tb", KABUM, {CARD: "480.00"}, seen_at=NINE),
        an_offer("kabum-pasta", "pasta", KABUM, {CARD: "25.00"}, seen_at=YESTERDAY_AT_NINE),
    ]
    problem = a_stale_problem(shopping_list, offers)

    with_extra = plan_of(shopping_list, problem, allocate(1, "kabum-ssd", 1), allocate_extra("kabum-pasta"))
    without_extra = plan_of(shopping_list, problem, allocate(1, "kabum-ssd", 1))

    assert (with_extra.data_as_of, with_extra.uses_stale_data) == (YESTERDAY_AT_NINE, True)
    assert (without_extra.data_as_of, without_extra.uses_stale_data) == (NINE, False)


def a_bare_plan(data_as_of: datetime | None, uses_stale_data: bool) -> BuyPlan:
    order = SourceOrder(KABUM, (a_planned_item("kabum-ssd", CARD),), Money.zero())
    return BuyPlan(BuyPlanId.new(), ShoppingListId.new(), NOW, (order,), data_as_of, uses_stale_data)


def test_a_plan_that_uses_stale_data_needs_its_as_of() -> None:
    with pytest.raises(ValueError, match="needs its data as-of"):
        a_bare_plan(None, uses_stale_data=True)


@pytest.mark.parametrize("uses_stale_data", [False, True])
def test_the_data_as_of_cannot_be_naive(uses_stale_data: bool) -> None:
    with pytest.raises(ValueError, match="as of a naive datetime"):
        a_bare_plan(datetime(2026, 12, 20, 9, 0), uses_stale_data)


def test_a_plan_without_an_as_of_is_valid_when_it_is_not_flagged() -> None:
    plan = a_bare_plan(None, uses_stale_data=False)

    assert (plan.data_as_of, plan.uses_stale_data) == (None, False)


@pytest.mark.parametrize("count", [0, 2])
def test_the_plan_keeps_how_many_listings_awaited_review_and_nothing_else_changes(
    ryzen_split: tuple[ShoppingList, PlanProblem], count: int
) -> None:
    shopping_list, problem = ryzen_split
    solution = PlanSolution((allocate(1, "kabum-ryzen-5-7600", 2), allocate(1, "pichau-ryzen-5-7600", 1)), True)
    plan_id = BuyPlanId.new()

    without_count = BuyPlan.from_solution(plan_id, shopping_list, problem, solution, NOW)
    plan = BuyPlan.from_solution(plan_id, shopping_list, problem, solution, NOW, listings_awaiting_review=count)

    assert without_count.listings_awaiting_review is None
    assert plan == replace(without_count, listings_awaiting_review=count)


def test_a_plan_cannot_have_a_negative_number_of_listings_awaiting_review() -> None:
    with pytest.raises(ValueError, match="-1 listings awaiting review"):
        replace(a_bare_plan(NOW, uses_stale_data=False), listings_awaiting_review=-1)


DEADLINE = date(2027, 1, 15)
MONDAY_AFTER = date(2027, 1, 18)


def a_deadline_problem(shopping_list: ShoppingList, offers: list[Offer], deadline: date | None) -> PlanProblem:
    result = PlanProblem.build(
        shopping_list.lines,
        offers,
        FREE_AT_BOTH,
        planned_at=NOW,
        useful_extras=shopping_list.useful_extras,
        deadline=deadline,
    )
    assert isinstance(result, Ok)
    return result.value


@pytest.mark.parametrize(
    ("deadline", "expected_arrival", "deadline_met", "expected_days_late"),
    [
        (DEADLINE, date(2027, 1, 13), True, []),
        (DEADLINE, DEADLINE, True, []),
        (DEADLINE, MONDAY_AFTER, False, [3]),
        (date(2026, 12, 30), date(2027, 1, 2), False, [3]),
        (None, MONDAY_AFTER, None, []),
        (None, None, None, []),
    ],
    ids=["early", "on the day", "late", "late over the year end", "no deadline", "no deadline and undated"],
)
def test_the_deadline_is_met_missed_or_absent(
    deadline: date | None, expected_arrival: date | None, deadline_met: bool | None, expected_days_late: list[int]
) -> None:
    shopping_list = a_shopping_list(SSD_DRAFT)
    offers = [an_offer("kabum-ssd", "ssd-1tb", KABUM, {CARD: "480.00"}, expected_arrival=expected_arrival)]
    problem = a_deadline_problem(shopping_list, offers, deadline)

    plan = plan_of(shopping_list, problem, allocate(1, "kabum-ssd", 1))

    assert plan.deadline == deadline
    assert plan.source_orders[0].items[0].expected_arrival == expected_arrival
    assert plan.deadline_met is deadline_met
    assert [late.days_late for late in plan.late_items] == expected_days_late


def test_a_line_split_over_two_late_offers_gives_two_late_items() -> None:
    shopping_list = a_shopping_list(LineDraft("Fan", 3, ("fan",), False, ()))
    offers = [
        an_offer("kabum-fan", "fan", KABUM, {CARD: "20.00"}, expected_arrival=date(2027, 1, 16)),
        an_offer("pichau-fan", "fan", PICHAU, {CARD: "20.00"}, expected_arrival=MONDAY_AFTER),
    ]
    problem = a_deadline_problem(shopping_list, offers, DEADLINE)

    plan = plan_of(shopping_list, problem, allocate(1, "kabum-fan", 1), allocate(1, "pichau-fan", 2))

    assert plan.late_items == (
        LateItem(1, "Fan", OfferId("pichau-fan"), Quantity(2), MONDAY_AFTER, 3),
        LateItem(1, "Fan", OfferId("kabum-fan"), Quantity(1), date(2027, 1, 16), 1),
    )


def test_a_late_extra_unit_of_a_line_is_a_late_item_and_an_on_time_useful_extra_is_not() -> None:
    shopping_list = a_list_with_extras(PASTA_DRAFT, lines=(LineDraft("Fan", 1, ("fan",), False, ()),))
    offers = [
        an_offer("kabum-fan", "fan", KABUM, {CARD: "20.00"}, expected_arrival=DEADLINE),
        an_offer("pichau-fan", "fan", PICHAU, {CARD: "30.00"}, expected_arrival=MONDAY_AFTER),
        an_offer("kabum-pasta", "pasta", KABUM, {CARD: "25.00"}, expected_arrival=DEADLINE),
    ]
    problem = a_deadline_problem(shopping_list, offers, DEADLINE)

    plan = plan_of(
        shopping_list,
        problem,
        allocate(1, "kabum-fan", 1),
        allocate(1, "pichau-fan", 1),
        allocate_extra("kabum-pasta"),
    )

    kabum, pichau = plan.source_orders
    assert [extra.expected_arrival for extra in (*kabum.extras, *pichau.extras)] == [DEADLINE, MONDAY_AFTER]
    assert plan.late_items == (LateItem(1, "Fan", OfferId("pichau-fan"), Quantity(1), MONDAY_AFTER, 3),)
    assert plan.deadline_met is False


def a_dated_item(line_number: int, offer_id: str, expected_arrival: date | None) -> PlannedItem:
    price = Money.of("10.00")
    return PlannedItem(
        line_number, "SSD", ProductId("ssd"), OfferId(offer_id), CARD, Quantity(1), price, (), expected_arrival
    )


def a_dated_extra(offer_id: str, expected_arrival: date | None) -> ExtraItem:
    price = Money.of("5.00")
    return ExtraItem(None, "Pasta", ProductId("pasta"), OfferId(offer_id), CARD, Quantity(1), price, expected_arrival)


def test_late_items_are_ordered_by_days_late_then_line_then_offer() -> None:
    kabum = SourceOrder(
        KABUM,
        (a_dated_item(1, "z-1", MONDAY_AFTER), a_dated_item(2, "b-2", MONDAY_AFTER), a_dated_item(3, "k-3", DEADLINE)),
        Money.zero(),
        extras=(a_dated_extra("a-pasta", MONDAY_AFTER),),
    )
    pichau = SourceOrder(
        PICHAU, (a_dated_item(2, "a-2", MONDAY_AFTER), a_dated_item(4, "p-4", date(2027, 1, 20))), Money.zero()
    )

    plan = BuyPlan(BuyPlanId.new(), ShoppingListId.new(), NOW, (kabum, pichau), NOW, deadline=DEADLINE)

    assert [(late.days_late, late.line_number, late.offer_id.value) for late in plan.late_items] == [
        (5, 4, "p-4"),
        (3, 1, "z-1"),
        (3, 2, "a-2"),
        (3, 2, "b-2"),
        (3, None, "a-pasta"),
    ]
    assert plan.late_items[-1].label == "Pasta"


@pytest.mark.parametrize(
    ("item_arrival", "extra_arrival", "offer_without_arrival"),
    [(None, DEADLINE, "kabum-ssd"), (DEADLINE, None, "kabum-pasta")],
    ids=["item", "extra"],
)
def test_a_plan_with_a_deadline_cannot_hold_an_undated_item(
    item_arrival: date | None, extra_arrival: date | None, offer_without_arrival: str
) -> None:
    order = SourceOrder(
        KABUM,
        (a_dated_item(1, "kabum-ssd", item_arrival),),
        Money.zero(),
        extras=(a_dated_extra("kabum-pasta", extra_arrival),),
    )

    with pytest.raises(ValueError, match=f"{offer_without_arrival}, which has no expected arrival"):
        BuyPlan(BuyPlanId.new(), ShoppingListId.new(), NOW, (order,), NOW, deadline=DEADLINE)
    assert BuyPlan(BuyPlanId.new(), ShoppingListId.new(), NOW, (order,), NOW).deadline_met is None


TDK_REFS = ("TDK-000101", "TDK-000104")


def test_a_line_split_over_two_sources_keeps_its_exact_refs_on_every_item_and_late_item() -> None:
    shopping_list = a_list_with_extras(PASTA_DRAFT, lines=(LineDraft("Fan", 2, ("fan",), False, TDK_REFS),))
    offers = [
        an_offer("kabum-fan", "fan", KABUM, {CARD: "20.00"}, stock=1, expected_arrival=DEADLINE),
        an_offer("pichau-fan", "fan", PICHAU, {CARD: "30.00"}, expected_arrival=MONDAY_AFTER),
        an_offer("kabum-pasta", "pasta", KABUM, {CARD: "25.00"}, expected_arrival=DEADLINE),
    ]
    problem = a_deadline_problem(shopping_list, offers, DEADLINE)

    plan = plan_of(
        shopping_list,
        problem,
        allocate(1, "kabum-fan", 1),
        allocate(1, "pichau-fan", 1),
        allocate_extra("kabum-pasta"),
    )

    assert [item.refs for order in plan.source_orders for item in order.items] == [TDK_REFS, TDK_REFS]
    assert [(late.offer_id.value, late.refs) for late in plan.late_items] == [("pichau-fan", TDK_REFS)]


def test_a_late_extra_unit_has_no_refs_although_its_line_has() -> None:
    shopping_list = a_shopping_list(LineDraft("Fan", 1, ("fan",), False, TDK_REFS))
    offers = [an_offer("kabum-fan", "fan", KABUM, {CARD: "20.00"}, expected_arrival=MONDAY_AFTER)]
    problem = a_deadline_problem(shopping_list, offers, DEADLINE)

    plan = plan_of(shopping_list, problem, allocate(1, "kabum-fan", 2))

    assert sorted(late.refs for late in plan.late_items) == [(), TDK_REFS]


RTX_DRAFT = LineDraft("RTX 5070", 3, ("rtx",), False, TDK_REFS)
FAN_DRAFT = LineDraft("Fan", 1, ("fan",), False, ("TDK-000200",))


def rtx_short_of_stock(*more_offers: Offer) -> tuple[ShoppingList, PlanProblem]:
    shopping_list = a_shopping_list(RTX_DRAFT, FAN_DRAFT)
    rtx = an_offer("kabum-rtx", "rtx", KABUM, {CARD: "4000.00"}, stock=2, seen_at=EIGHT)
    fan = an_offer("kabum-fan", "fan", KABUM, {CARD: "20.00"}, seen_at=NINE)
    return shopping_list, a_problem(shopping_list, [rtx, fan, *more_offers], FREE_AT_BOTH)


def test_an_incomplete_plan_buys_the_rest_and_ignores_the_offers_of_its_unfulfillable_line() -> None:
    shopping_list, problem = rtx_short_of_stock()

    plan = plan_of(shopping_list, problem, allocate(2, "kabum-fan", 1))

    assert plan.unfulfillable_lines == (
        UnfulfillableLine(1, "RTX 5070", Quantity(3), UnfulfillableReason.INSUFFICIENT_STOCK, TDK_REFS, 2),
    )
    assert plan.unfulfillable_lines[0].description == "insufficient stock (2 of 3)"
    assert plan.is_complete is False
    assert [item.line_number for item in plan.source_orders[0].items] == [2]
    assert plan.data_as_of == NINE
    assert plan.cheapest_per_item_total == plan.real_total == Money.of("20.00")


def test_the_lines_left_out_by_the_solver_join_the_others_in_line_order() -> None:
    shopping_list = a_shopping_list(FAN_DRAFT, RTX_DRAFT, LineDraft("SSD", 1, ("ssd",), False, ()))
    offers = [
        an_offer("kabum-fan", "fan", KABUM, {CARD: "20.00"}),
        an_offer("kabum-ssd", "ssd", KABUM, {PIX: "400.00"}),
    ]
    problem = a_problem(shopping_list, offers, FREE_AT_BOTH)
    solution = PlanSolution((allocate(3, "kabum-ssd", 1, PIX),), True, uncovered_lines=frozenset({1}))

    plan = BuyPlan.from_solution(BuyPlanId.new(), shopping_list, problem, solution, NOW)

    assert [(line.line_number, line.reason, line.refs) for line in plan.unfulfillable_lines] == [
        (1, UnfulfillableReason.NO_VALID_COMBINATION, ("TDK-000200",)),
        (2, UnfulfillableReason.NO_OFFERS, TDK_REFS),
    ]
    assert plan.cheapest_per_item_total == Money.of("400.00")


@pytest.mark.parametrize("deadline", [None, DEADLINE])
def test_a_plan_that_buys_nothing_has_zero_totals_and_no_as_of(deadline: date | None) -> None:
    shopping_list = a_shopping_list(RTX_DRAFT)
    problem = a_deadline_problem(shopping_list, [], deadline)

    plan = plan_of(shopping_list, problem)

    assert plan.source_orders == ()
    assert plan.pay_now == plan.cashback == plan.real_total == plan.optimistic_real_total == Money.zero()
    assert (plan.data_as_of, plan.uses_stale_data) == (None, False)
    assert (plan.deadline, plan.deadline_met, plan.late_items) == (deadline, None, ())
    assert (plan.is_complete, plan.proven_optimal, plan.single_store) == (False, True, None)
    assert plan.cheapest_per_item_saving is not None
    assert (plan.cheapest_per_item_saving.amount, plan.cheapest_per_item_saving.percent) == (Money.zero(), Decimal(0))


def test_an_incomplete_plan_whose_items_arrive_on_time_meets_its_deadline() -> None:
    shopping_list = a_shopping_list(RTX_DRAFT, FAN_DRAFT)
    offers = [an_offer("kabum-fan", "fan", KABUM, {CARD: "20.00"}, expected_arrival=DEADLINE)]
    problem = a_deadline_problem(shopping_list, offers, DEADLINE)

    plan = plan_of(shopping_list, problem, allocate(2, "kabum-fan", 1))

    assert (plan.deadline_met, plan.is_complete) == (True, False)


def test_a_plan_needs_an_order_or_an_unfulfillable_line() -> None:
    with pytest.raises(ValueError, match="needs an order or an unfulfillable line"):
        BuyPlan(BuyPlanId.new(), ShoppingListId.new(), NOW, ())


def test_a_line_cannot_be_both_bought_and_unfulfillable() -> None:
    order = SourceOrder(KABUM, (a_planned_item("kabum-ssd", CARD),), Money.zero())
    ssd = UnfulfillableLine(1, "SSD", Quantity(1), UnfulfillableReason.NO_OFFERS, ())

    with pytest.raises(ValueError, match="line 1 is both bought and unfulfillable"):
        BuyPlan(BuyPlanId.new(), ShoppingListId.new(), NOW, (order,), unfulfillable_lines=(ssd,))


@pytest.mark.parametrize(
    ("allocations", "uncovered_lines", "message"),
    [
        ((("kabum-fan", 2),), frozenset({2}), "for unfulfillable line 2"),
        ((), frozenset({1, 2}), r"unknown lines \[1\]"),
        ((), frozenset({7}), r"unknown lines \[7\]"),
        ((), frozenset[int](), "line 2 needs 1 units"),
    ],
    ids=["buys a line left out", "leaves out a line already set apart", "unknown line", "forgets a line"],
)
def test_a_solution_that_contradicts_its_uncovered_lines_is_rejected(
    allocations: tuple[tuple[str, int], ...], uncovered_lines: frozenset[int], message: str
) -> None:
    shopping_list, problem = rtx_short_of_stock()
    bought = tuple(allocate(line_number, offer_id, 1) for offer_id, line_number in allocations)
    solution = PlanSolution(bought, True, uncovered_lines=uncovered_lines)

    with pytest.raises(ValueError, match=message):
        BuyPlan.from_solution(BuyPlanId.new(), shopping_list, problem, solution, NOW)


def two_items_and_their_single_store() -> tuple[ShoppingList, PlanProblem, PlanSolution]:
    """The issue's savings: R$ 18,022.10 over two orders against R$ 19,980.00 at Kabum alone."""
    shopping_list = a_shopping_list(
        LineDraft("RTX 5070", 1, ("rtx",), False, ()), LineDraft("Ryzen 9", 1, ("ryzen",), False, ())
    )
    offers = [
        an_offer("kabum-rtx", "rtx", KABUM, {CARD: "10000.00"}, seen_at=EIGHT),
        an_offer("pichau-rtx", "rtx", PICHAU, {CARD: "8042.10"}, seen_at=NINE),
        an_offer("kabum-ryzen", "ryzen", KABUM, {CARD: "9980.00"}, seen_at=NINE),
    ]
    kabum_alone = SingleStoreSolution((allocate(1, "kabum-rtx", 1), allocate(2, "kabum-ryzen", 1)))
    solution = PlanSolution(
        (allocate(1, "pichau-rtx", 1), allocate(2, "kabum-ryzen", 1)), True, single_store=kabum_alone
    )
    return shopping_list, a_problem(shopping_list, offers, FREE_AT_BOTH), solution


def test_the_saving_against_the_single_store_names_the_store() -> None:
    plan = BuyPlan.from_solution(BuyPlanId.new(), *two_items_and_their_single_store(), NOW)

    assert plan.real_total == Money.of("18022.10")
    assert plan.single_store is not None
    assert (plan.single_store.order_group, plan.single_store.total) == (KABUM, Money.of("19980.00"))
    assert plan.single_store_saving is not None
    assert plan.single_store_saving.amount == Money.of("1957.90")
    assert plan.single_store_saving.percent == Decimal("9.8")


def test_an_older_offer_used_only_by_a_baseline_does_not_change_the_as_of() -> None:
    plan = BuyPlan.from_solution(BuyPlanId.new(), *two_items_and_their_single_store(), NOW)

    assert plan.data_as_of == NINE


def test_a_single_store_solution_over_two_orders_is_rejected() -> None:
    shopping_list, problem, solution = two_items_and_their_single_store()
    two_orders = PlanSolution(solution.allocations, True, single_store=SingleStoreSolution(solution.allocations))

    with pytest.raises(ValueError, match="has 2 orders"):
        BuyPlan.from_solution(BuyPlanId.new(), shopping_list, problem, two_orders, NOW)


@pytest.mark.parametrize(
    ("bought", "expected_baseline"),
    [("kabum-ssd", "480.00"), ("pichau-ssd", "300.00")],
    ids=["on-time plan", "plan three days late"],
)
def test_the_cheapest_offer_per_item_may_be_as_late_as_the_plan_but_not_later(
    bought: str, expected_baseline: str
) -> None:
    shopping_list = a_shopping_list(SSD_DRAFT)
    offers = [
        an_offer("kabum-ssd", "ssd-1tb", KABUM, {CARD: "480.00"}, expected_arrival=DEADLINE),
        an_offer("pichau-ssd", "ssd-1tb", PICHAU, {CARD: "300.00"}, expected_arrival=MONDAY_AFTER),
        an_offer("pichau-ssd-2", "ssd-1tb", PICHAU, {CARD: "100.00"}, expected_arrival=date(2027, 1, 19)),
    ]
    problem = a_deadline_problem(shopping_list, offers, DEADLINE)

    plan = plan_of(shopping_list, problem, allocate(1, bought, 1))

    assert plan.cheapest_per_item_total == Money.of(expected_baseline)


def test_a_per_item_fee_counts_every_unit_extras_included() -> None:
    shopping_list = a_shopping_list(LineDraft("SSD 1TB", 2, ("ssd-1tb",), False, ("ref-ssd",)))
    rule = ShippingRule(KABUM, Money.of("10.00"), charge=FeeCharge.PER_ITEM)
    offer = an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, {CARD: "100.00"})
    problem = a_problem(shopping_list, [offer], [rule])

    plan = plan_of(shopping_list, problem, allocate(1, "kabum-ssd-1tb", 3))

    [order] = plan.source_orders
    assert [item.quantity for item in order.items] == [Quantity(2)]
    assert [extra.quantity for extra in order.extras] == [Quantity(1)]
    assert order.shipping == Money.of("30.00")
    assert order.total == Money.of("330.00")
    assert order.shipping_basis is ShippingBasis.RULE


def test_a_free_shipping_coupon_waives_the_whole_per_item_fee() -> None:
    shopping_list = a_shopping_list(LineDraft("SSD 1TB", 2, ("ssd-1tb",), False, ()))
    rule = ShippingRule(KABUM, Money.of("10.00"), charge=FeeCharge.PER_ITEM)
    offer = an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, {CARD: "100.00"})
    coupon = a_coupon("FRETEGRATIS", FreeShipping(), KABUM)
    problem = a_coupon_problem(shopping_list, [offer], [coupon], shipping_rules=[rule])

    plan = plan_with_coupons(shopping_list, problem, [allocate(1, "kabum-ssd-1tb", 2)], [(KABUM, "FRETEGRATIS")])

    order = plan.source_orders[0]
    assert order.shipping == Money.zero()
    assert order.free_shipping_coupon == CouponCode("FRETEGRATIS")
    assert order.total == Money.of("200.00")
    assert order.shipping_basis is ShippingBasis.RULE


def test_an_order_free_by_threshold_keeps_the_basis_of_its_terms() -> None:
    shopping_list = a_shopping_list(LineDraft("SSD 1TB", 1, ("ssd-1tb",), False, ()))
    rule = ShippingRule(KABUM, Money.of("10.00"), Money.of("300.00"), FeeCharge.PER_ITEM, ShippingBasis.ESTIMATE)
    offer = an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, {CARD: "310.00"})
    problem = a_problem(shopping_list, [offer], [rule])

    plan = plan_of(shopping_list, problem, allocate(1, "kabum-ssd-1tb", 1))

    order = plan.source_orders[0]
    assert order.shipping == Money.zero()
    assert order.shipping_basis is ShippingBasis.ESTIMATE


def test_each_order_shows_the_basis_of_the_shipping_terms_it_used() -> None:
    shopping_list = a_shopping_list(
        LineDraft("Ryzen 5 7600", 1, ("ryzen-5-7600",), False, ()),
        LineDraft("SSD 1TB", 1, ("ssd-1tb",), False, ()),
    )
    offers = [
        an_offer("kabum-ryzen-5-7600", "ryzen-5-7600", KABUM, {CARD: "1049.00"}),
        an_offer("pichau-ssd-1tb", "ssd-1tb", PICHAU, {CARD: "500.00"}),
    ]
    rules = [
        ShippingRule(KABUM, Money.of("29.90"), basis=ShippingBasis.RULE),
        ShippingRule(PICHAU, Money.of("45.00"), basis=ShippingBasis.ESTIMATE),
    ]
    problem = a_problem(shopping_list, offers, rules)

    plan = plan_of(shopping_list, problem, allocate(1, "kabum-ryzen-5-7600", 1), allocate(2, "pichau-ssd-1tb", 1))

    assert [(order.order_group, order.shipping, order.shipping_basis) for order in plan.source_orders] == [
        (KABUM, Money.of("29.90"), ShippingBasis.RULE),
        (PICHAU, Money.of("45.00"), ShippingBasis.ESTIMATE),
    ]


def test_an_order_created_without_a_basis_has_none() -> None:
    order = SourceOrder(KABUM, (a_planned_item("kabum-ssd", CARD),), Money.zero())

    assert order.shipping_basis is None


def test_late_items_keep_the_estimated_arrival_mark_of_their_offer() -> None:
    shopping_list = a_list_with_extras(PASTA_DRAFT, lines=(LineDraft("Fan", 2, ("fan",), False, ("pc-1",)),))
    late = date(2027, 1, 18)  # 3 days after the 15 Jan deadline
    offers = [
        an_offer("kabum-fan", "fan", KABUM, {CARD: "20.00"}, stock=1, expected_arrival=late, arrival_is_estimated=True),
        an_offer("pichau-fan", "fan", PICHAU, {CARD: "30.00"}, expected_arrival=late),
        an_offer("kabum-pasta", "pasta", KABUM, {CARD: "25.00"}, expected_arrival=DEADLINE, arrival_is_estimated=True),
    ]
    problem = a_deadline_problem(shopping_list, offers, DEADLINE)

    plan = plan_of(
        shopping_list, problem, allocate(1, "kabum-fan", 1), allocate(1, "pichau-fan", 1), allocate_extra("kabum-pasta")
    )

    assert [(late.offer_id.value, late.days_late, late.arrival_is_estimated) for late in plan.late_items] == [
        ("kabum-fan", 3, True),
        ("pichau-fan", 3, False),
    ]
    assert [
        (item.offer_id.value, item.arrival_is_estimated) for order in plan.source_orders for item in order.items
    ] == [("kabum-fan", True), ("pichau-fan", False)]
    assert [
        (extra.offer_id.value, extra.arrival_is_estimated) for order in plan.source_orders for extra in order.extras
    ] == [("kabum-pasta", True)]


def test_planned_items_keep_whether_their_arrival_is_estimated() -> None:
    shopping_list = a_list_with_extras(PASTA_DRAFT, lines=(LineDraft("SSD 1TB", 1, ("ssd-1tb",), False, ()),))
    arrival = date(2026, 12, 30)
    offers = [
        an_offer(
            "kabum-ssd-1tb", "ssd-1tb", KABUM, {CARD: "480.00"}, expected_arrival=arrival, arrival_is_estimated=True
        ),
        an_offer("kabum-pasta", "pasta", KABUM, {CARD: "25.00"}, expected_arrival=date(2026, 12, 24)),
    ]
    problem = an_extras_problem(shopping_list, offers, [ShippingRule(KABUM, Money.zero())])

    plan = plan_of(shopping_list, problem, allocate(1, "kabum-ssd-1tb", 1), allocate_extra("kabum-pasta"))

    order = plan.source_orders[0]
    assert [(item.expected_arrival, item.arrival_is_estimated) for item in order.items] == [(arrival, True)]
    assert [(extra.expected_arrival, extra.arrival_is_estimated) for extra in order.extras] == [
        (date(2026, 12, 24), False)
    ]


def test_a_planned_item_cannot_be_marked_as_estimated_without_an_arrival() -> None:
    with pytest.raises(ValueError, match="offer kabum-ssd cannot be marked as an estimated arrival without a date"):
        PlannedItem(
            1,
            "SSD",
            ProductId("ssd"),
            OfferId("kabum-ssd"),
            CARD,
            Quantity(1),
            Money.of("10.00"),
            (),
            None,
            True,
        )


def test_an_extra_item_cannot_be_marked_as_estimated_without_an_arrival() -> None:
    with pytest.raises(ValueError, match="offer kabum-pasta cannot be marked as an estimated arrival without a date"):
        ExtraItem(
            None,
            "Pasta",
            ProductId("pasta"),
            OfferId("kabum-pasta"),
            CARD,
            Quantity(1),
            Money.of("5.00"),
            None,
            True,
        )
