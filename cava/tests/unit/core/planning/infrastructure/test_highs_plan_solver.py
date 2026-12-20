from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from cava.core.planning.application.ports.plan_solver import NoFeasiblePlan
from cava.core.planning.domain.buy_plan import AppliedCoupon, BuyPlan, BuyPlanId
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
from cava.core.planning.domain.offer import Offer, OfferId, ShippingRule
from cava.core.planning.domain.plan_problem import Allocation, CouponUse, PlanProblem, PlanSolution
from cava.core.planning.domain.shopping_list import Line, ShoppingList, ShoppingListId
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, PlanningMode, ProductId, Quantity
from cava.core.planning.infrastructure.solver.highs_plan_solver import HighsPlanSolver
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok

TIME_LIMIT = timedelta(seconds=5)
NOW = datetime(2026, 12, 20, 14, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM = OrderGroup("Kabum")
PICHAU = OrderGroup("Pichau")
TERABYTE = OrderGroup("Terabyte")
MELI_SELLER_A = OrderGroup("Mercado Livre", "Vendedor A")
MELI_SELLER_B = OrderGroup("Mercado Livre", "Vendedor B")


def a_line(line_number: int, label: str, quantity: int, *products: str) -> Line:
    return Line(line_number, label, Quantity(quantity), tuple(ProductId(product) for product in products), False, ())


def an_offer(
    offer_id: str,
    product: str,
    group: OrderGroup,
    prices: dict[PaymentMethod, str],
    *,
    stock: int | None = None,
    per_customer_limit: int | None = None,
) -> Offer:
    return Offer(
        offer_id=OfferId(offer_id),
        product_id=ProductId(product),
        order_group=group,
        condition=Condition.NEW,
        unit_prices=frozendict({method: Money.of(price) for method, price in prices.items()}),
        stock=stock,
        per_customer_limit=per_customer_limit,
        seen_at=datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE),
        expected_arrival=None,
    )


def card(price: str) -> dict[PaymentMethod, str]:
    return {PaymentMethod.CARD: price}


def shipping(*fees: tuple[OrderGroup, str]) -> tuple[ShippingRule, ...]:
    return tuple(ShippingRule(group, Money.of(fee)) for group, fee in fees)


def built(lines: list[Line], offers: list[Offer], rules: tuple[ShippingRule, ...]) -> PlanProblem:
    match PlanProblem.build(lines, offers, rules):
        case Ok(problem):
            return problem
        case Err(rejected):
            pytest.fail(f"unexpected rejection: {rejected.message}")


def solved(problem: PlanProblem) -> PlanSolution:
    match HighsPlanSolver().solve(problem, TIME_LIMIT):
        case Ok(solution):
            return solution
        case Err(failure):
            pytest.fail(f"unexpected solver failure: {failure.message}")


def allocation(line_number: int, offer_id: str, units: int, method: PaymentMethod = PaymentMethod.CARD) -> Allocation:
    return Allocation(line_number, OfferId(offer_id), method, Quantity(units))


def pix_and_card(pix: str, card_price: str) -> dict[PaymentMethod, str]:
    return {PaymentMethod.PIX: pix, PaymentMethod.CARD: card_price}


def shipping_with_thresholds(*rules: tuple[OrderGroup, str, str | None]) -> tuple[ShippingRule, ...]:
    return tuple(
        ShippingRule(group, Money.of(fee), None if threshold is None else Money.of(threshold))
        for group, fee, threshold in rules
    )


def pay_now(problem: PlanProblem, solution: PlanSolution) -> Money:
    items_by_group: dict[OrderGroup, Decimal] = {}
    for each in solution.allocations:
        offer = problem.offer(each.offer_id)
        items_by_group[offer.order_group] = (
            items_by_group.get(offer.order_group, Decimal(0))
            + offer.unit_prices[each.payment_method].amount * each.units.units
        )
    shipping_fees = sum(
        (problem.shipping_for(group, Money(items)).amount for group, items in items_by_group.items()), Decimal(0)
    )
    return Money(sum(items_by_group.values(), Decimal(0)) + shipping_fees)


def assert_one_payment_method_per_order_group(problem: PlanProblem, solution: PlanSolution) -> None:
    methods_by_group: dict[OrderGroup, set[PaymentMethod]] = {}
    for each in solution.allocations:
        methods_by_group.setdefault(problem.offer(each.offer_id).order_group, set()).add(each.payment_method)
    assert all(len(methods) == 1 for methods in methods_by_group.values()), methods_by_group


def test_a_per_customer_limit_splits_the_line_between_sources() -> None:
    problem = built(
        [a_line(1, "RTX 4060", 3, "rtx-4060")],
        [
            an_offer("kabum-rtx", "rtx-4060", KABUM, card("1049.00"), per_customer_limit=2),
            an_offer("pichau-rtx", "rtx-4060", PICHAU, card("1079.00"), stock=10),
        ],
        shipping((KABUM, "0.00"), (PICHAU, "0.00")),
    )

    solution = solved(problem)

    assert solution.allocations == (allocation(1, "kabum-rtx", 2), allocation(1, "pichau-rtx", 1))
    assert_one_payment_method_per_order_group(problem, solution)


def test_shipping_is_paid_once_when_two_lines_are_cheaper_at_one_group() -> None:
    problem = built(
        [a_line(1, "SSD", 1, "ssd"), a_line(2, "Cabo", 1, "cabo")],
        [
            an_offer("kabum-ssd", "ssd", KABUM, card("300.00")),
            an_offer("kabum-cabo", "cabo", KABUM, card("20.00")),
            an_offer("pichau-ssd", "ssd", PICHAU, card("310.00")),
            an_offer("pichau-cabo", "cabo", PICHAU, card("25.00")),
        ],
        shipping((KABUM, "25.00"), (PICHAU, "25.00")),
    )
    solution = solved(problem)

    assert solution.allocations == (allocation(1, "kabum-ssd", 1), allocation(2, "kabum-cabo", 1))
    assert_one_payment_method_per_order_group(problem, solution)


def test_shipping_drives_consolidation_into_one_order() -> None:
    problem = built(
        [a_line(1, "SSD", 1, "ssd"), a_line(2, "Cabo", 1, "cabo")],
        [
            an_offer("terabyte-ssd", "ssd", TERABYTE, card("295.00")),
            an_offer("kabum-ssd", "ssd", KABUM, card("300.00")),
            an_offer("kabum-cabo", "cabo", KABUM, card("20.00")),
        ],
        shipping((KABUM, "10.00"), (TERABYTE, "25.00")),
    )
    solution = solved(problem)

    assert solution.allocations == (allocation(1, "kabum-ssd", 1), allocation(2, "kabum-cabo", 1))
    assert_one_payment_method_per_order_group(problem, solution)


def test_the_cheaper_accepted_alternative_product_is_chosen() -> None:
    problem = built(
        [a_line(1, "SSD 1TB", 1, "ssd-kingston", "ssd-crucial")],
        [
            an_offer("kabum-kingston", "ssd-kingston", KABUM, card("320.00")),
            an_offer("kabum-crucial", "ssd-crucial", KABUM, card("299.90")),
        ],
        shipping((KABUM, "0.00")),
    )

    assert solved(problem).allocations == (allocation(1, "kabum-crucial", 1),)


def test_an_offer_without_stock_or_limit_is_unlimited() -> None:
    problem = built(
        [a_line(1, "Cabo", 5, "cabo")],
        [an_offer("kabum-cabo", "cabo", KABUM, card("20.00"))],
        shipping((KABUM, "15.00")),
    )

    assert solved(problem).allocations == (allocation(1, "kabum-cabo", 5),)


def test_the_cheaper_payment_method_of_an_offer_is_used() -> None:
    problem = built(
        [a_line(1, "Ryzen", 1, "ryzen")],
        [an_offer("kabum-ryzen", "ryzen", KABUM, {PaymentMethod.CARD: "1099.00", PaymentMethod.PIX: "989.10"})],
        shipping((KABUM, "0.00")),
    )

    assert solved(problem).allocations == (allocation(1, "kabum-ryzen", 1, PaymentMethod.PIX),)


def gpu_and_cable_at_pichau_or_kabum(pichau_gpu_card_price: str, kabum_fee: str) -> PlanProblem:
    return built(
        [a_line(1, "RTX 5070", 1, "rtx-5070"), a_line(2, "Cabo 12V-2x6", 1, "cabo-12v")],
        [
            an_offer("pichau-rtx", "rtx-5070", PICHAU, pix_and_card("3869.91", pichau_gpu_card_price)),
            an_offer("pichau-cabo", "cabo-12v", PICHAU, card("49.90")),
            an_offer("kabum-cabo", "cabo-12v", KABUM, {PaymentMethod.PIX: "55.00"}),
        ],
        shipping((PICHAU, "0.00"), (KABUM, kabum_fee)),
    )


def test_a_card_only_item_moves_to_another_source_so_its_order_can_use_pix() -> None:
    # US-BP-4: mixing PIX and card at Pichau would cost 3,919.81, but one order cannot mix methods (BR-BP-7).
    problem = gpu_and_cable_at_pichau_or_kabum(pichau_gpu_card_price="4299.90", kabum_fee="20.00")
    solution = solved(problem)

    assert solution.allocations == (
        allocation(1, "pichau-rtx", 1, PaymentMethod.PIX),
        allocation(2, "kabum-cabo", 1, PaymentMethod.PIX),
    )
    assert pay_now(problem, solution) == Money.of("3944.91")
    assert_one_payment_method_per_order_group(problem, solution)


def test_the_item_moves_for_pix_while_the_pix_saving_beats_the_extra_order() -> None:
    problem = gpu_and_cable_at_pichau_or_kabum(pichau_gpu_card_price="3900.00", kabum_fee="20.00")
    solution = solved(problem)

    assert solution.allocations == (
        allocation(1, "pichau-rtx", 1, PaymentMethod.PIX),
        allocation(2, "kabum-cabo", 1, PaymentMethod.PIX),
    )
    assert pay_now(problem, solution) == Money.of("3944.91")
    assert_one_payment_method_per_order_group(problem, solution)


def test_the_whole_order_goes_by_card_when_moving_the_item_costs_more_than_the_pix_saving() -> None:
    problem = gpu_and_cable_at_pichau_or_kabum(pichau_gpu_card_price="3900.00", kabum_fee="40.00")
    solution = solved(problem)

    assert solution.allocations == (allocation(1, "pichau-rtx", 1), allocation(2, "pichau-cabo", 1))
    assert pay_now(problem, solution) == Money.of("3949.90")
    assert_one_payment_method_per_order_group(problem, solution)


def test_demand_beyond_the_total_capacity_has_no_feasible_plan() -> None:
    problem = built(
        [a_line(1, "RTX 4060", 3, "rtx-4060")],
        [
            an_offer("kabum-rtx", "rtx-4060", KABUM, card("1049.00"), per_customer_limit=1),
            an_offer("pichau-rtx", "rtx-4060", PICHAU, card("1079.00"), stock=1),
        ],
        shipping((KABUM, "0.00"), (PICHAU, "0.00")),
    )

    assert HighsPlanSolver().solve(problem, TIME_LIMIT) == Err(NoFeasiblePlan())


def test_an_ordinary_problem_is_solved_to_proven_optimality() -> None:
    problem = built(
        [a_line(1, "Cabo", 1, "cabo")],
        [an_offer("kabum-cabo", "cabo", KABUM, card("20.00"))],
        shipping((KABUM, "15.00")),
    )

    assert solved(problem).proven_optimal is True


def a_coupon(
    code: str,
    group: OrderGroup,
    discount: CouponDiscount,
    *,
    minimum: CouponMinimum | None = None,
    eligible: tuple[str, ...] | None = None,
    stackable: bool | None = None,
    multi_use: bool = False,
    verification: CouponVerification = CouponVerification.VERIFIED,
    cashback_provider: str | None = None,
) -> Coupon:
    return Coupon(
        code=CouponCode(code),
        order_group=group,
        discount=discount,
        minimum=minimum,
        eligible_products=None if eligible is None else frozenset(ProductId(product) for product in eligible),
        stackable=stackable,
        multi_use=multi_use,
        verification=verification,
        cashback_provider=cashback_provider,
    )


def percent_off(percent: str, cap: str | None = None) -> PercentOff:
    return PercentOff(Decimal(percent), None if cap is None else Money.of(cap))


def amount_off(amount: str) -> AmountOff:
    return AmountOff(Money.of(amount))


def minimum_of(amount: str, base: CouponMinimumBase) -> CouponMinimum:
    return CouponMinimum(Money.of(amount), base)


def built_with_coupons(
    lines: list[Line],
    offers: list[Offer],
    rules: tuple[ShippingRule, ...],
    coupons: list[Coupon],
    coupon_price_bases: tuple[CouponPriceBaseRule, ...] = (),
    *,
    cashback_rules: tuple[CashbackRule, ...] = (),
) -> PlanProblem:
    match PlanProblem.build(
        lines,
        offers,
        rules,
        coupons=coupons,
        coupon_price_bases=coupon_price_bases,
        cashback_rules=cashback_rules,
        planned_at=NOW,
    ):
        case Ok(problem):
            return problem
        case Err(rejected):
            pytest.fail(f"unexpected rejection: {rejected.message}")


def plan_of(problem: PlanProblem, solution: PlanSolution) -> BuyPlan:
    shopping_list = ShoppingList(ShoppingListId.new(), "Cupons", PlanningMode.PURCHASE, problem.lines, NOW)
    return BuyPlan.from_solution(BuyPlanId.new(), shopping_list, problem, solution, NOW)


def use(group: OrderGroup, code: str) -> CouponUse:
    return CouponUse(group, CouponCode(code))


def applied(code: str, discount: str) -> AppliedCoupon:
    return AppliedCoupon(CouponCode(code), Money.of(discount))


def test_a_percent_coupon_is_limited_by_its_cap() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD 4TB", 1, "ssd-4tb")],
        [an_offer("kabum-ssd", "ssd-4tb", KABUM, card("2000.00"))],
        shipping((KABUM, "0.00")),
        [a_coupon("TATU10", KABUM, percent_off("10", cap="100.00"))],
    )
    solution = solved(problem)

    assert solution.coupon_uses == (use(KABUM, "TATU10"),)
    assert plan_of(problem, solution).pay_now == Money.of("1900.00")


def test_a_coupon_whose_minimum_is_not_met_is_not_used() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD 4TB", 1, "ssd-4tb")],
        [an_offer("kabum-ssd", "ssd-4tb", KABUM, card("1400.00"))],
        shipping((KABUM, "0.00")),
        [
            a_coupon(
                "TATU10",
                KABUM,
                percent_off("10", cap="100.00"),
                minimum=minimum_of("1500.00", CouponMinimumBase.ELIGIBLE_ITEMS),
            )
        ],
    )
    solution = solved(problem)

    assert solution.coupon_uses == ()
    assert plan_of(problem, solution).pay_now == Money.of("1400.00")


def test_the_better_of_two_non_stackable_coupons_is_used() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD 4TB", 1, "ssd-4tb")],
        [an_offer("kabum-ssd", "ssd-4tb", KABUM, card("2000.00"))],
        shipping((KABUM, "0.00")),
        [
            a_coupon("TATU10", KABUM, percent_off("10", cap="150.00")),
            a_coupon("DESCONTO100", KABUM, amount_off("100.00"), stackable=False),
        ],
    )
    solution = solved(problem)

    assert solution.coupon_uses == (use(KABUM, "TATU10"),)
    assert plan_of(problem, solution).pay_now == Money.of("1850.00")


def test_a_fixed_coupon_above_the_eligible_subtotal_gives_only_the_eligible_subtotal() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD", 1, "ssd"), a_line(2, "Cabo", 1, "cabo")],
        [
            an_offer("kabum-ssd", "ssd", KABUM, card("500.00")),
            an_offer("kabum-cabo", "cabo", KABUM, card("150.00")),
        ],
        shipping((KABUM, "0.00")),
        [a_coupon("CABO200", KABUM, amount_off("200.00"), eligible=("cabo",))],
    )
    solution = solved(problem)
    plan = plan_of(problem, solution)

    assert solution.coupon_uses == (use(KABUM, "CABO200"),)
    assert plan.source_orders[0].coupons == (applied("CABO200", "150.00"),)
    assert plan.pay_now == Money.of("500.00")


def test_two_stackable_coupons_are_both_used() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD 2TB", 1, "ssd-2tb")],
        [an_offer("kabum-ssd", "ssd-2tb", KABUM, card("1000.00"))],
        shipping((KABUM, "0.00")),
        [
            a_coupon("CLUBE50", KABUM, amount_off("50.00"), stackable=True),
            a_coupon("APP30", KABUM, amount_off("30.00"), stackable=True),
        ],
    )
    solution = solved(problem)

    assert solution.coupon_uses == (use(KABUM, "APP30"), use(KABUM, "CLUBE50"))
    assert plan_of(problem, solution).pay_now == Money.of("920.00")


def test_a_coupon_moves_an_item_to_another_source() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD 2TB", 1, "ssd-2tb")],
        [
            an_offer("kabum-ssd", "ssd-2tb", KABUM, card("1000.00")),
            an_offer("pichau-ssd", "ssd-2tb", PICHAU, card("950.00")),
        ],
        shipping((KABUM, "0.00"), (PICHAU, "0.00")),
        [a_coupon("KABUM100", KABUM, amount_off("100.00"))],
    )
    solution = solved(problem)

    assert solution.allocations == (allocation(1, "kabum-ssd", 1),)
    assert solution.coupon_uses == (use(KABUM, "KABUM100"),)
    assert plan_of(problem, solution).pay_now == Money.of("900.00")


def test_a_coupon_minimum_on_the_whole_order_drives_grouping() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD", 1, "ssd"), a_line(2, "Memória", 1, "ram")],
        [
            an_offer("kabum-ssd", "ssd", KABUM, card("800.00")),
            an_offer("kabum-ram", "ram", KABUM, card("800.00")),
            an_offer("pichau-ssd", "ssd", PICHAU, card("750.00")),
            an_offer("pichau-ram", "ram", PICHAU, card("750.00")),
        ],
        shipping((KABUM, "0.00"), (PICHAU, "0.00")),
        [
            a_coupon(
                "KABUM200",
                KABUM,
                amount_off("200.00"),
                minimum=minimum_of("1500.00", CouponMinimumBase.WHOLE_ORDER),
                eligible=("ssd",),
            )
        ],
    )
    solution = solved(problem)

    assert solution.allocations == (allocation(1, "kabum-ssd", 1), allocation(2, "kabum-ram", 1))
    assert solution.coupon_uses == (use(KABUM, "KABUM200"),)
    assert plan_of(problem, solution).pay_now == Money.of("1400.00")


def two_mercado_livre_sellers_with(meli50_multi_use: bool) -> PlanProblem:
    return built_with_coupons(
        [a_line(1, "SSD", 1, "ssd"), a_line(2, "Memória", 1, "ram")],
        [
            an_offer("meli-a-ssd", "ssd", MELI_SELLER_A, card("500.00")),
            an_offer("meli-b-ram", "ram", MELI_SELLER_B, card("300.00")),
        ],
        shipping((MELI_SELLER_A, "0.00"), (MELI_SELLER_B, "0.00")),
        [
            a_coupon("MELI50", MELI_SELLER_A, amount_off("50.00"), multi_use=meli50_multi_use),
            a_coupon("MELI50", MELI_SELLER_B, amount_off("50.00"), multi_use=meli50_multi_use),
        ],
    )


def test_a_single_use_code_is_used_on_one_order_of_the_plan() -> None:
    problem = two_mercado_livre_sellers_with(meli50_multi_use=False)
    solution = solved(problem)

    assert len(solution.coupon_uses) == 1
    assert solution.coupon_uses[0].code == CouponCode("MELI50")
    assert plan_of(problem, solution).pay_now == Money.of("750.00")


def test_a_multi_use_code_is_used_on_every_order_of_the_plan() -> None:
    problem = two_mercado_livre_sellers_with(meli50_multi_use=True)
    solution = solved(problem)

    assert solution.coupon_uses == (use(MELI_SELLER_A, "MELI50"), use(MELI_SELLER_B, "MELI50"))
    assert plan_of(problem, solution).pay_now == Money.of("700.00")


def test_a_coupon_on_the_card_price_is_subtracted_from_the_pix_price() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD 2TB", 1, "ssd-2tb")],
        [an_offer("kabum-ssd", "ssd-2tb", KABUM, pix_and_card("900.00", "1000.00"))],
        shipping((KABUM, "0.00")),
        [a_coupon("TATU10", KABUM, percent_off("10"))],
        coupon_price_bases=(CouponPriceBaseRule("Kabum", CouponPriceBase.CARD_PRICE),),
    )
    solution = solved(problem)
    plan = plan_of(problem, solution)

    assert solution.allocations == (allocation(1, "kabum-ssd", 1, PaymentMethod.PIX),)
    assert solution.coupon_uses == (use(KABUM, "TATU10"),)
    assert plan.source_orders[0].coupons == (applied("TATU10", "100.00"),)
    assert plan.pay_now == Money.of("800.00")


def test_stacked_coupons_never_take_an_order_below_zero() -> None:
    problem = built_with_coupons(
        [a_line(1, "Cabo", 1, "cabo")],
        [an_offer("kabum-cabo", "cabo", KABUM, card("200.00"))],
        shipping((KABUM, "20.00")),
        [
            a_coupon("APP150", KABUM, amount_off("150.00"), stackable=True),
            a_coupon("CLUBE150", KABUM, amount_off("150.00"), stackable=True),
        ],
    )
    solution = solved(problem)
    order = plan_of(problem, solution).source_orders[0]

    assert solution.coupon_uses == (use(KABUM, "APP150"), use(KABUM, "CLUBE150"))
    assert order.coupons == (applied("APP150", "150.00"), applied("CLUBE150", "50.00"))
    assert order.total == Money.of("20.00")


def test_paying_by_card_wins_when_only_the_card_price_meets_the_coupon_minimum() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD 2TB", 1, "ssd-2tb")],
        [an_offer("kabum-ssd", "ssd-2tb", KABUM, pix_and_card("950.00", "1000.00"))],
        shipping((KABUM, "0.00")),
        [
            a_coupon(
                "KABUM100",
                KABUM,
                amount_off("100.00"),
                minimum=minimum_of("1000.00", CouponMinimumBase.ELIGIBLE_ITEMS),
            )
        ],
    )
    solution = solved(problem)

    assert solution.allocations == (allocation(1, "kabum-ssd", 1),)
    assert solution.coupon_uses == (use(KABUM, "KABUM100"),)
    assert plan_of(problem, solution).pay_now == Money.of("900.00")


def test_a_problem_without_coupons_uses_none() -> None:
    problem = built(
        [a_line(1, "Cabo", 1, "cabo")],
        [an_offer("kabum-cabo", "cabo", KABUM, card("20.00"))],
        shipping((KABUM, "15.00")),
    )

    assert solved(problem).coupon_uses == ()


def test_grouping_both_items_at_one_store_reaches_free_shipping() -> None:
    problem = built(
        [a_line(1, "SSD 1TB", 1, "ssd-1tb"), a_line(2, "Cabo SATA", 1, "cabo-sata")],
        [
            an_offer("kabum-ssd", "ssd-1tb", KABUM, card("280.00")),
            an_offer("kabum-cabo", "cabo-sata", KABUM, card("30.00")),
            an_offer("pichau-ssd", "ssd-1tb", PICHAU, card("270.00")),
            an_offer("pichau-cabo", "cabo-sata", PICHAU, card("32.00")),
        ],
        shipping_with_thresholds((KABUM, "25.00", "300.00"), (PICHAU, "40.00", "500.00")),
    )

    solution = solved(problem)

    assert solution.allocations == (allocation(1, "kabum-ssd", 1), allocation(2, "kabum-cabo", 1))
    assert pay_now(problem, solution) == Money.of("310.00")
    assert plan_of(problem, solution).pay_now == Money.of("310.00")


@pytest.mark.parametrize(
    ("kabum_threshold", "expected_allocations", "expected_pay_now"),
    [
        ("300.00", (allocation(1, "kabum-ssd", 1), allocation(2, "kabum-cabo", 1)), "310.00"),
        (None, (allocation(1, "kabum-ssd", 1), allocation(2, "pichau-cabo", 1)), "325.00"),
    ],
)
def test_the_free_shipping_threshold_makes_grouping_beat_splitting(
    kabum_threshold: str | None, expected_allocations: tuple[Allocation, ...], expected_pay_now: str
) -> None:
    problem = built(
        [a_line(1, "SSD 1TB", 1, "ssd-1tb"), a_line(2, "Cabo SATA", 1, "cabo-sata")],
        [
            an_offer("kabum-ssd", "ssd-1tb", KABUM, card("280.00")),
            an_offer("kabum-cabo", "cabo-sata", KABUM, card("30.00")),
            an_offer("pichau-cabo", "cabo-sata", PICHAU, card("20.00")),
        ],
        shipping_with_thresholds((KABUM, "25.00", kabum_threshold), (PICHAU, "0.00", None)),
    )

    solution = solved(problem)

    assert solution.allocations == expected_allocations
    assert pay_now(problem, solution) == Money.of(expected_pay_now)


def test_the_free_shipping_threshold_is_reached_on_the_price_paid() -> None:
    problem = built(
        [a_line(1, "SSD 1TB", 1, "ssd-1tb")],
        [an_offer("kabum-ssd", "ssd-1tb", KABUM, pix_and_card("295.00", "305.00"))],
        shipping_with_thresholds((KABUM, "25.00", "300.00")),
    )

    solution = solved(problem)

    assert solution.allocations == (allocation(1, "kabum-ssd", 1, PaymentMethod.CARD),)
    assert pay_now(problem, solution) == Money.of("305.00")


def test_an_order_exactly_at_the_threshold_ships_free() -> None:
    problem = built(
        [a_line(1, "SSD 1TB", 1, "ssd-1tb")],
        [an_offer("kabum-ssd", "ssd-1tb", KABUM, card("300.00"))],
        shipping_with_thresholds((KABUM, "25.00", "300.00")),
    )

    solution = solved(problem)

    assert pay_now(problem, solution) == Money.of("300.00")
    assert plan_of(problem, solution).pay_now == Money.of("300.00")


def test_no_extra_units_are_bought_to_reach_the_threshold() -> None:
    problem = built(
        [a_line(1, "SSD 1TB", 1, "ssd-1tb"), a_line(2, "Pasta térmica", 1, "pasta")],
        [
            an_offer("kabum-ssd", "ssd-1tb", KABUM, card("290.00")),
            an_offer("kabum-pasta", "pasta", KABUM, card("5.00")),
        ],
        shipping_with_thresholds((KABUM, "25.00", "300.00")),
    )

    solution = solved(problem)

    assert solution.allocations == (allocation(1, "kabum-ssd", 1), allocation(2, "kabum-pasta", 1))
    assert pay_now(problem, solution) == Money.of("320.00")


def test_a_threshold_on_a_zero_fee_changes_nothing() -> None:
    problem = built(
        [a_line(1, "SSD 1TB", 1, "ssd-1tb")],
        [an_offer("kabum-ssd", "ssd-1tb", KABUM, card("100.00"))],
        shipping_with_thresholds((KABUM, "0.00", "300.00")),
    )

    solution = solved(problem)

    assert pay_now(problem, solution) == Money.of("100.00")


def test_the_free_shipping_threshold_is_checked_before_coupons() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD 1TB", 1, "ssd-1tb")],
        [an_offer("kabum-ssd", "ssd-1tb", KABUM, card("310.00"))],
        shipping_with_thresholds((KABUM, "25.00", "300.00")),
        [a_coupon("FIXO20", KABUM, amount_off("20.00"))],
    )

    solution = solved(problem)

    assert solution.coupon_uses == (use(KABUM, "FIXO20"),)
    plan = plan_of(problem, solution)
    assert plan.source_orders[0].shipping == Money.zero()
    assert plan.pay_now == Money.of("290.00")


def test_a_stackable_free_shipping_coupon_combines_with_a_percent_coupon() -> None:
    problem = built_with_coupons(
        [a_line(1, "Placa-mãe", 1, "placa-mae")],
        [an_offer("terabyte-placa", "placa-mae", TERABYTE, card("1600.00"))],
        shipping((TERABYTE, "45.00")),
        [
            a_coupon(
                "FRETEGRATIS",
                TERABYTE,
                FreeShipping(),
                minimum=minimum_of("1000.00", CouponMinimumBase.WHOLE_ORDER),
                stackable=True,
            ),
            a_coupon("TERA5", TERABYTE, percent_off("5", cap="200.00"), stackable=False),
        ],
    )
    solution = solved(problem)
    order = plan_of(problem, solution).source_orders[0]

    assert solution.coupon_uses == (use(TERABYTE, "FRETEGRATIS"), use(TERABYTE, "TERA5"))
    assert order.shipping == Money.zero()
    assert order.free_shipping_coupon == CouponCode("FRETEGRATIS")
    assert order.coupons == (applied("TERA5", "80.00"),)
    assert order.total == Money.of("1520.00")


@pytest.mark.parametrize(
    ("with_free_shipping_coupon", "expected_allocations", "expected_pay_now"),
    [
        (True, (allocation(1, "kabum-ssd", 1), allocation(2, "kabum-cabo", 1)), "1010.00"),
        (False, (allocation(1, "pichau-ssd", 1), allocation(2, "pichau-cabo", 1)), "1030.00"),
    ],
)
def test_a_free_shipping_coupon_drives_grouping(
    with_free_shipping_coupon: bool, expected_allocations: tuple[Allocation, ...], expected_pay_now: str
) -> None:
    free_shipping_coupon = a_coupon(
        "FRETEGRATIS", KABUM, FreeShipping(), minimum=minimum_of("1000.00", CouponMinimumBase.WHOLE_ORDER)
    )
    problem = built_with_coupons(
        [a_line(1, "SSD", 1, "ssd"), a_line(2, "Cabo", 1, "cabo")],
        [
            an_offer("kabum-ssd", "ssd", KABUM, card("950.00")),
            an_offer("kabum-cabo", "cabo", KABUM, card("60.00")),
            an_offer("pichau-ssd", "ssd", PICHAU, card("960.00")),
            an_offer("pichau-cabo", "cabo", PICHAU, card("70.00")),
        ],
        shipping((KABUM, "45.00"), (PICHAU, "0.00")),
        [free_shipping_coupon] if with_free_shipping_coupon else [],
    )
    solution = solved(problem)

    assert solution.allocations == expected_allocations
    assert plan_of(problem, solution).pay_now == Money.of(expected_pay_now)


def test_the_threshold_and_a_free_shipping_coupon_waive_the_fee_once() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD", 1, "ssd")],
        [an_offer("kabum-ssd", "ssd", KABUM, card("1000.00"))],
        shipping_with_thresholds((KABUM, "45.00", "500.00")),
        [a_coupon("FRETEGRATIS", KABUM, FreeShipping())],
    )
    solution = solved(problem)
    order = plan_of(problem, solution).source_orders[0]

    assert order.shipping == Money.zero()
    assert order.free_shipping_coupon is None
    assert order.total == Money.of("1000.00")


def kabum_verified_and_pichau_unverified_coupons() -> PlanProblem:
    return built_with_coupons(
        [a_line(1, "SSD", 1, "ssd"), a_line(2, "Cabo", 1, "cabo")],
        [
            an_offer("kabum-ssd", "ssd", KABUM, {PaymentMethod.PIX: "2000.00"}),
            an_offer("pichau-cabo", "cabo", PICHAU, {PaymentMethod.PIX: "1200.00"}),
        ],
        shipping((KABUM, "0.00"), (PICHAU, "0.00")),
        [
            a_coupon("TATU10", KABUM, amount_off("150.00")),
            a_coupon("PICH5", PICHAU, amount_off("60.00"), verification=CouponVerification.UNVERIFIED),
        ],
    )


def test_the_primary_coupons_are_verified_and_the_optimistic_ones_add_the_unverified() -> None:
    problem = kabum_verified_and_pichau_unverified_coupons()
    solution = solved(problem)
    plan = plan_of(problem, solution)

    assert solution.coupon_uses == (use(KABUM, "TATU10"),)
    assert solution.optimistic_coupon_uses == (use(KABUM, "TATU10"), use(PICHAU, "PICH5"))
    assert plan.pay_now == Money.of("3050.00")
    assert plan.optimistic_pay_now == Money.of("2990.00")


def test_an_unverified_coupon_never_moves_the_allocation() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD", 1, "ssd")],
        [
            an_offer("kabum-ssd", "ssd", KABUM, card("1000.00")),
            an_offer("pichau-ssd", "ssd", PICHAU, card("1010.00")),
        ],
        shipping((KABUM, "0.00"), (PICHAU, "0.00")),
        [a_coupon("PICH50", PICHAU, amount_off("50.00"), verification=CouponVerification.UNVERIFIED)],
    )
    solution = solved(problem)
    plan = plan_of(problem, solution)

    assert solution.allocations == (allocation(1, "kabum-ssd", 1),)
    assert solution.coupon_uses == ()
    assert solution.optimistic_coupon_uses == ()
    assert plan.optimistic_pay_now == plan.pay_now == Money.of("1000.00")


def test_only_verified_coupons_give_no_optimistic_coupon_uses() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD", 1, "ssd")],
        [an_offer("kabum-ssd", "ssd", KABUM, card("1000.00"))],
        shipping((KABUM, "0.00")),
        [a_coupon("TATU10", KABUM, amount_off("150.00"))],
    )

    assert solved(problem).optimistic_coupon_uses is None


def test_a_non_stackable_free_shipping_coupon_loses_to_a_better_non_stackable_coupon() -> None:
    problem = built_with_coupons(
        [a_line(1, "Placa-mãe", 1, "placa-mae")],
        [an_offer("terabyte-placa", "placa-mae", TERABYTE, card("1600.00"))],
        shipping((TERABYTE, "45.00")),
        [
            a_coupon("FRETEGRATIS", TERABYTE, FreeShipping(), stackable=False),
            a_coupon("TERA5", TERABYTE, percent_off("5", cap="200.00"), stackable=False),
        ],
    )
    solution = solved(problem)
    order = plan_of(problem, solution).source_orders[0]

    assert solution.coupon_uses == (use(TERABYTE, "TERA5"),)
    assert order.shipping == Money.of("45.00")
    assert order.total == Money.of("1565.00")


def test_an_order_uses_one_of_two_free_shipping_coupons() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD", 1, "ssd")],
        [an_offer("kabum-ssd", "ssd", KABUM, card("1000.00"))],
        shipping((KABUM, "45.00")),
        [
            a_coupon("FRETEGRATIS", KABUM, FreeShipping()),
            a_coupon("FRETEAPP", KABUM, FreeShipping()),
        ],
    )
    solution = solved(problem)
    order = plan_of(problem, solution).source_orders[0]

    assert len(solution.coupon_uses) == 1
    assert order.shipping == Money.zero()
    assert order.total == Money.of("1000.00")


def test_a_free_shipping_coupon_needs_an_eligible_item_in_the_order() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD", 1, "ssd"), a_line(2, "Cabo", 1, "cabo")],
        [
            an_offer("kabum-ssd", "ssd", KABUM, card("500.00")),
            an_offer("kabum-cabo", "cabo", KABUM, card("60.00")),
            an_offer("pichau-cabo", "cabo", PICHAU, card("10.00")),
        ],
        shipping((KABUM, "45.00"), (PICHAU, "0.00")),
        [a_coupon("FRETECABO", KABUM, FreeShipping(), eligible=("cabo",))],
    )
    solution = solved(problem)

    assert solution.allocations == (allocation(1, "kabum-ssd", 1), allocation(2, "pichau-cabo", 1))
    assert solution.coupon_uses == ()
    assert plan_of(problem, solution).pay_now == Money.of("555.00")


MELIUZ = "Méliuz"


def a_cashback_rule(
    source: str,
    percent: str,
    *,
    provider: str = MELIUZ,
    kind: CashbackKind = CashbackKind.PORTAL,
    cap: str | None = None,
    minimum: str | None = None,
    void_with_outside_coupons: bool = False,
    provider_enabled: bool = True,
) -> CashbackRule:
    return CashbackRule(
        source=source,
        provider=provider,
        kind=kind,
        percent=Decimal(percent),
        cap=None if cap is None else Money.of(cap),
        minimum=None if minimum is None else Money.of(minimum),
        void_with_outside_coupons=void_with_outside_coupons,
        provider_enabled=provider_enabled,
    )


def earned(provider: str, kind: CashbackKind, amount: str) -> EarnedCashback:
    return EarnedCashback(provider, kind, Money.of(amount))


def ssd_at_kabum_for(price: str, coupons: list[Coupon], *cashback_rules: CashbackRule) -> PlanProblem:
    return built_with_coupons(
        [a_line(1, "SSD 4TB", 1, "ssd-4tb")],
        [an_offer("kabum-ssd", "ssd-4tb", KABUM, {PaymentMethod.PIX: price})],
        shipping((KABUM, "0.00")),
        coupons,
        cashback_rules=cashback_rules,
    )


MELIUZ_AT_KABUM = a_cashback_rule("Kabum", "3", cap="50.00", minimum="500.00")
VOIDABLE_MELIUZ_AT_KABUM = a_cashback_rule("Kabum", "3", cap="50.00", minimum="500.00", void_with_outside_coupons=True)


def test_the_coupon_is_used_and_the_cashback_is_capped() -> None:
    problem = ssd_at_kabum_for("2000.00", [a_coupon("CUPOM100", KABUM, amount_off("100.00"))], MELIUZ_AT_KABUM)
    solution = solved(problem)
    plan = plan_of(problem, solution)

    assert solution.coupon_uses == (use(KABUM, "CUPOM100"),)
    assert plan.source_orders[0].earned_cashback == (earned(MELIUZ, CashbackKind.PORTAL, "50.00"),)
    assert plan.pay_now == Money.of("1900.00")
    assert plan.cashback == Money.of("50.00")
    assert plan.real_total == Money.of("1850.00")


def test_cashback_moves_the_item_to_a_dearer_source() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD 2TB", 1, "ssd-2tb")],
        [
            an_offer("kabum-ssd", "ssd-2tb", KABUM, card("1000.00")),
            an_offer("pichau-ssd", "ssd-2tb", PICHAU, card("1030.00")),
        ],
        shipping((KABUM, "0.00"), (PICHAU, "0.00")),
        [],
        cashback_rules=(a_cashback_rule("Pichau", "10"),),
    )
    solution = solved(problem)
    plan = plan_of(problem, solution)

    assert solution.allocations == (allocation(1, "pichau-ssd", 1),)
    assert plan.pay_now == Money.of("1030.00")
    assert plan.cashback == Money.of("103.00")
    assert plan.real_total == Money.of("927.00")


def test_the_cashback_minimum_is_met_before_coupons() -> None:
    problem = ssd_at_kabum_for("520.00", [a_coupon("FIXO30", KABUM, amount_off("30.00"))], MELIUZ_AT_KABUM)
    solution = solved(problem)
    plan = plan_of(problem, solution)

    assert solution.coupon_uses == (use(KABUM, "FIXO30"),)
    assert plan.cashback == Money.of("14.70")
    assert plan.real_total == Money.of("475.30")


def test_an_order_below_the_cashback_minimum_earns_nothing() -> None:
    problem = ssd_at_kabum_for("499.99", [], MELIUZ_AT_KABUM)
    plan = plan_of(problem, solved(problem))

    assert plan.cashback == Money.zero()
    assert plan.real_total == Money.of("499.99")


def test_an_order_earns_only_the_best_of_two_portals() -> None:
    problem = ssd_at_kabum_for("2000.00", [], MELIUZ_AT_KABUM, a_cashback_rule("Kabum", "5", provider="Cuponomia"))
    plan = plan_of(problem, solved(problem))

    assert plan.source_orders[0].earned_cashback == (earned("Cuponomia", CashbackKind.PORTAL, "100.00"),)
    assert plan.real_total == Money.of("1900.00")


def test_the_sources_own_program_stacks_with_the_portal() -> None:
    problem = ssd_at_kabum_for(
        "2000.00",
        [],
        a_cashback_rule("Kabum", "5", provider="Cuponomia"),
        a_cashback_rule("Kabum", "1", provider="Kabum", kind=CashbackKind.SOURCE_PROGRAM),
    )
    plan = plan_of(problem, solved(problem))

    assert plan.source_orders[0].earned_cashback == (
        earned("Cuponomia", CashbackKind.PORTAL, "100.00"),
        earned("Kabum", CashbackKind.SOURCE_PROGRAM, "20.00"),
    )
    assert plan.cashback == Money.of("120.00")
    assert plan.real_total == Money.of("1880.00")


@pytest.mark.parametrize(
    ("coupon_amount", "expected_coupon_uses", "expected_cashback", "expected_real_total"),
    [
        ("100.00", (use(KABUM, "TATU10"),), "0.00", "1900.00"),
        ("30.00", (), "50.00", "1950.00"),
    ],
)
def test_an_outside_coupon_is_weighed_against_the_cashback_it_voids(
    coupon_amount: str,
    expected_coupon_uses: tuple[CouponUse, ...],
    expected_cashback: str,
    expected_real_total: str,
) -> None:
    problem = ssd_at_kabum_for(
        "2000.00", [a_coupon("TATU10", KABUM, amount_off(coupon_amount))], VOIDABLE_MELIUZ_AT_KABUM
    )
    solution = solved(problem)
    plan = plan_of(problem, solution)

    assert solution.coupon_uses == expected_coupon_uses
    assert plan.cashback == Money.of(expected_cashback)
    assert plan.real_total == Money.of(expected_real_total)


def test_a_coupon_from_the_same_portal_keeps_the_cashback() -> None:
    problem = ssd_at_kabum_for(
        "2000.00",
        [a_coupon("MELIUZ100", KABUM, amount_off("100.00"), cashback_provider=MELIUZ)],
        VOIDABLE_MELIUZ_AT_KABUM,
    )
    solution = solved(problem)
    plan = plan_of(problem, solution)

    assert solution.coupon_uses == (use(KABUM, "MELIUZ100"),)
    assert plan.pay_now == Money.of("1900.00")
    assert plan.cashback == Money.of("50.00")
    assert plan.real_total == Money.of("1850.00")


def test_a_disabled_cashback_rule_never_reaches_the_model() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD 2TB", 1, "ssd-2tb")],
        [
            an_offer("kabum-ssd", "ssd-2tb", KABUM, card("1000.00")),
            an_offer("pichau-ssd", "ssd-2tb", PICHAU, card("1030.00")),
        ],
        shipping((KABUM, "0.00"), (PICHAU, "0.00")),
        [],
        cashback_rules=(a_cashback_rule("Pichau", "10", provider_enabled=False),),
    )
    solution = solved(problem)
    plan = plan_of(problem, solution)

    assert problem.cashback_rules == ()
    assert solution.allocations == (allocation(1, "kabum-ssd", 1),)
    assert plan.cashback == Money.zero()
    assert plan.real_total == Money.of("1000.00")


def test_the_optimistic_solve_skips_an_unverified_coupon_that_voids_more_cashback() -> None:
    problem = ssd_at_kabum_for(
        "2000.00",
        [a_coupon("TATU30", KABUM, amount_off("30.00"), verification=CouponVerification.UNVERIFIED)],
        VOIDABLE_MELIUZ_AT_KABUM,
    )
    solution = solved(problem)
    plan = plan_of(problem, solution)

    assert solution.optimistic_coupon_uses == ()
    assert plan.optimistic_cashback == plan.cashback == Money.of("50.00")
    assert plan.optimistic_real_total == plan.real_total == Money.of("1950.00")


def test_the_optimistic_solve_uses_an_unverified_coupon_that_keeps_the_cashback() -> None:
    problem = ssd_at_kabum_for(
        "2000.00",
        [
            a_coupon(
                "MELIUZ100",
                KABUM,
                amount_off("100.00"),
                verification=CouponVerification.UNVERIFIED,
                cashback_provider=MELIUZ,
            )
        ],
        VOIDABLE_MELIUZ_AT_KABUM,
    )
    solution = solved(problem)
    plan = plan_of(problem, solution)

    assert solution.optimistic_coupon_uses == (use(KABUM, "MELIUZ100"),)
    assert plan.real_total == Money.of("1950.00")
    assert plan.optimistic_pay_now == Money.of("1900.00")
    assert plan.optimistic_cashback == Money.of("50.00")
    assert plan.optimistic_real_total == Money.of("1850.00")


def test_a_marketplace_rule_earns_per_seller_order_with_its_own_cap() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD", 1, "ssd"), a_line(2, "Memória", 1, "ram")],
        [
            an_offer("meli-a-ssd", "ssd", MELI_SELLER_A, card("500.00")),
            an_offer("meli-b-ram", "ram", MELI_SELLER_B, card("150.00")),
        ],
        shipping((MELI_SELLER_A, "0.00"), (MELI_SELLER_B, "0.00")),
        [],
        cashback_rules=(a_cashback_rule("Mercado Livre", "10", cap="20.00"),),
    )
    plan = plan_of(problem, solved(problem))

    assert [order.earned_cashback for order in plan.source_orders] == [
        (earned(MELIUZ, CashbackKind.PORTAL, "20.00"),),
        (earned(MELIUZ, CashbackKind.PORTAL, "15.00"),),
    ]
    assert plan.cashback == Money.of("35.00")
    assert plan.real_total == Money.of("615.00")
