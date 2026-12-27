import itertools
import random
import time
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import Enum, auto
from types import SimpleNamespace
from typing import Any

import highspy
import pytest

from cava.core.planning.application.ports.plan_solver import NoFeasiblePlan, SolverGaveUp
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
from cava.core.planning.domain.shopping_list import (
    DEFAULT_EXTRA_UNITS_CAP,
    Line,
    ShoppingList,
    ShoppingListId,
    UsefulExtra,
)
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


def a_line(line_number: int, label: str, quantity: int, *products: str, cap: int = DEFAULT_EXTRA_UNITS_CAP) -> Line:
    accepted_products = tuple(ProductId(product) for product in products)
    return Line(line_number, label, Quantity(quantity), accepted_products, False, (), cap)


def an_offer(
    offer_id: str,
    product: str,
    group: OrderGroup,
    prices: dict[PaymentMethod, str],
    *,
    stock: int | None = None,
    per_customer_limit: int | None = None,
    arrives: date | None = None,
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
        expected_arrival=arrives,
    )


def card(price: str) -> dict[PaymentMethod, str]:
    return {PaymentMethod.CARD: price}


def shipping(*fees: tuple[OrderGroup, str]) -> tuple[ShippingRule, ...]:
    return tuple(ShippingRule(group, Money.of(fee)) for group, fee in fees)


def built(lines: list[Line], offers: list[Offer], rules: tuple[ShippingRule, ...]) -> PlanProblem:
    match PlanProblem.build(lines, offers, rules, planned_at=NOW):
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
    useful_extras: tuple[UsefulExtra, ...] = (),
    deadline: date | None = None,
) -> PlanProblem:
    match PlanProblem.build(
        lines,
        offers,
        rules,
        coupons=coupons,
        coupon_price_bases=coupon_price_bases,
        cashback_rules=cashback_rules,
        planned_at=NOW,
        useful_extras=useful_extras,
        deadline=deadline,
    ):
        case Ok(problem):
            return problem
        case Err(rejected):
            pytest.fail(f"unexpected rejection: {rejected.message}")


def plan_of(problem: PlanProblem, solution: PlanSolution) -> BuyPlan:
    shopping_list = ShoppingList(
        ShoppingListId.new(), "Cupons", PlanningMode.PURCHASE, problem.lines, NOW, problem.useful_extras
    )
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


@pytest.mark.parametrize(("pasta_cap", "pasta_units", "expected_pay_now"), [(0, 1, "320.00"), (1, 2, "300.00")])
def test_an_extra_unit_reaches_the_threshold_only_when_the_cap_allows_it(
    pasta_cap: int, pasta_units: int, expected_pay_now: str
) -> None:
    problem = built(
        [a_line(1, "SSD 1TB", 1, "ssd-1tb"), a_line(2, "Pasta térmica", 1, "pasta", cap=pasta_cap)],
        [
            an_offer("kabum-ssd", "ssd-1tb", KABUM, card("290.00")),
            an_offer("kabum-pasta", "pasta", KABUM, card("5.00")),
        ],
        shipping_with_thresholds((KABUM, "25.00", "300.00")),
    )

    solution = solved(problem)

    assert solution.allocations == (allocation(1, "kabum-ssd", 1), allocation(2, "kabum-pasta", pasta_units))
    assert pay_now(problem, solution) == Money.of(expected_pay_now)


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


def useful_extra(label: str, *products: str) -> UsefulExtra:
    return UsefulExtra(label, tuple(ProductId(product) for product in products))


def extra_allocation(offer_id: str, method: PaymentMethod = PaymentMethod.CARD) -> Allocation:
    return Allocation(None, OfferId(offer_id), method, Quantity(1))


PASTA = useful_extra("Pasta térmica", "pasta")


def fans(quantity: int, cap: int, fee: str, *, stock: int | None = None) -> PlanProblem:
    return built(
        [a_line(1, "Fan", quantity, "fan", cap=cap)],
        [an_offer("kabum-fan", "fan", KABUM, card("20.00"), stock=stock)],
        shipping_with_thresholds((KABUM, fee, "60.00")),
    )


def main_item_and_pasta(
    price: str,
    pasta_price: str,
    *,
    fee: str = "0.00",
    threshold: str | None = None,
    coupons: list[Coupon] | None = None,
    cashback_rules: tuple[CashbackRule, ...] = (),
) -> PlanProblem:
    return built_with_coupons(
        [a_line(1, "Cooler", 1, "cooler", cap=0)],
        [
            an_offer("kabum-cooler", "cooler", KABUM, card(price)),
            an_offer("kabum-pasta", "pasta", KABUM, card(pasta_price)),
        ],
        shipping_with_thresholds((KABUM, fee, threshold)),
        coupons or [],
        cashback_rules=cashback_rules,
        useful_extras=(PASTA,),
    )


WITH_PASTA = (allocation(1, "kabum-cooler", 1), extra_allocation("kabum-pasta"))
WITHOUT_PASTA = (allocation(1, "kabum-cooler", 1),)


@pytest.mark.parametrize(
    ("quantity", "cap", "fee", "expected_units", "expected_real_total"),
    [
        (2, 1, "30.00", 3, "60.00"),
        (2, 0, "30.00", 2, "70.00"),
        (1, 1, "45.00", 1, "65.00"),
        (1, 2, "45.00", 3, "60.00"),
    ],
    ids=["AC1.1", "AC1.2", "AC1.3", "a cap of 2 reaches the threshold"],
)
def test_extra_units_of_a_line_stay_within_its_cap(
    quantity: int, cap: int, fee: str, expected_units: int, expected_real_total: str
) -> None:
    problem = fans(quantity, cap, fee)
    solution = solved(problem)

    assert solution.allocations == (allocation(1, "kabum-fan", expected_units),)
    assert plan_of(problem, solution).real_total == Money.of(expected_real_total)


def test_the_stock_limits_needed_and_extra_units_together() -> None:
    problem = fans(2, 1, "30.00", stock=2)
    solution = solved(problem)

    assert solution.allocations == (allocation(1, "kabum-fan", 2),)
    assert plan_of(problem, solution).real_total == Money.of("70.00")


def test_the_cap_covers_all_offers_and_products_of_the_line() -> None:
    problem = built(
        [a_line(1, "Fan", 1, "fan-a", "fan-b")],
        [an_offer("kabum-a", "fan-a", KABUM, card("20.00")), an_offer("kabum-b", "fan-b", KABUM, card("20.00"))],
        shipping_with_thresholds((KABUM, "45.00", "60.00")),
    )
    solution = solved(problem)

    assert sum(each.units.units for each in solution.allocations) == 1
    assert plan_of(problem, solution).real_total == Money.of("65.00")


@pytest.mark.parametrize(
    ("pasta_price", "threshold", "expected_allocations", "expected_real_total"),
    [
        ("25.00", "290.00", WITH_PASTA, "295.00"),
        ("35.00", "290.00", WITHOUT_PASTA, "300.00"),
        ("30.00", "300.00", WITHOUT_PASTA, "300.00"),
        ("29.99", "299.99", WITH_PASTA, "299.99"),
    ],
    ids=["AC2.1", "AC2.2", "AC3.1 tie", "one centavo cheaper"],
)
def test_a_useful_extra_is_bought_only_when_it_lowers_the_real_total(
    pasta_price: str, threshold: str, expected_allocations: tuple[Allocation, ...], expected_real_total: str
) -> None:
    problem = main_item_and_pasta("270.00", pasta_price, fee="30.00", threshold=threshold)
    solution = solved(problem)

    assert solution.allocations == expected_allocations
    assert solution.proven_optimal is True
    assert plan_of(problem, solution).real_total == Money.of(expected_real_total)


def test_a_useful_extra_accepted_by_a_line_with_cap_zero_is_not_bought() -> None:
    problem = built_with_coupons(
        [a_line(1, "Fan", 2, "fan", cap=0)],
        [an_offer("kabum-fan", "fan", KABUM, card("20.00"))],
        shipping_with_thresholds((KABUM, "30.00", "60.00")),
        [],
        useful_extras=(useful_extra("Fan extra", "fan"),),
    )
    solution = solved(problem)

    assert solution.allocations == (allocation(1, "kabum-fan", 2),)
    assert plan_of(problem, solution).real_total == Money.of("70.00")


def test_a_second_extra_that_changes_nothing_is_not_bought() -> None:
    # The coupon makes both extras free and one reaches the threshold, so buying both costs the same as buying one:
    # only the fewer-units solve leaves the second out.
    problem = built_with_coupons(
        [a_line(1, "Cooler", 1, "cooler", cap=0)],
        [
            an_offer("kabum-cooler", "cooler", KABUM, card("270.00")),
            an_offer("kabum-pasta", "pasta", KABUM, card("30.00")),
            an_offer("kabum-cabo", "cabo", KABUM, card("30.00")),
        ],
        shipping_with_thresholds((KABUM, "30.00", "290.00")),
        [a_coupon("GRATIS200", KABUM, amount_off("200.00"), eligible=("pasta", "cabo"))],
        useful_extras=(PASTA, useful_extra("Cabo", "cabo")),
    )
    solution = solved(problem)
    [order] = plan_of(problem, solution).source_orders

    assert [extra.quantity for extra in order.extras] == [Quantity(1)]
    assert order.real_total == Money.of("270.00")


def test_a_second_paid_extra_is_not_bought_once_the_first_reached_the_threshold() -> None:
    problem = built_with_coupons(
        [a_line(1, "Cooler", 1, "cooler", cap=0)],
        [
            an_offer("kabum-cooler", "cooler", KABUM, card("270.00")),
            an_offer("kabum-pasta", "pasta", KABUM, card("25.00")),
            an_offer("kabum-cabo", "cabo", KABUM, card("26.00")),
        ],
        shipping_with_thresholds((KABUM, "30.00", "290.00")),
        [],
        useful_extras=(PASTA, useful_extra("Cabo", "cabo")),
    )
    solution = solved(problem)

    assert solution.allocations == WITH_PASTA
    assert plan_of(problem, solution).real_total == Money.of("295.00")


def test_only_one_unit_is_bought_per_useful_extra() -> None:
    problem = built_with_coupons(
        [a_line(1, "Cooler", 1, "cooler", cap=0)],
        [
            an_offer("kabum-cooler", "cooler", KABUM, card("270.00")),
            an_offer("kabum-pasta", "pasta", KABUM, card("5.00")),
            an_offer("kabum-pasta-pro", "pasta-pro", KABUM, card("6.00")),
        ],
        shipping_with_thresholds((KABUM, "30.00", "280.00")),
        [],
        useful_extras=(useful_extra("Pasta térmica", "pasta", "pasta-pro"),),
    )

    assert solved(problem).allocations == WITHOUT_PASTA


def test_an_extra_reaches_a_verified_coupon_minimum() -> None:
    coupon = a_coupon(
        "CUPOM100", KABUM, amount_off("100.00"), minimum=minimum_of("1500.00", CouponMinimumBase.WHOLE_ORDER)
    )
    problem = main_item_and_pasta("1480.00", "25.00", coupons=[coupon])
    solution = solved(problem)

    assert solution.allocations == WITH_PASTA
    assert solution.coupon_uses == (use(KABUM, "CUPOM100"),)
    assert plan_of(problem, solution).real_total == Money.of("1405.00")


def test_an_extra_makes_a_coupon_eligible() -> None:
    coupon = a_coupon("FRETEPASTA", KABUM, FreeShipping(), eligible=("pasta",))
    problem = main_item_and_pasta("270.00", "25.00", fee="30.00", coupons=[coupon])
    solution = solved(problem)

    assert solution.allocations == WITH_PASTA
    assert plan_of(problem, solution).real_total == Money.of("295.00")


def test_an_extra_reaches_a_cashback_minimum_although_pay_now_rises() -> None:
    problem = main_item_and_pasta(
        "480.00", "25.00", cashback_rules=(a_cashback_rule("Kabum", "10", cap="50.00", minimum="500.00"),)
    )
    solution = solved(problem)
    plan = plan_of(problem, solution)

    assert solution.allocations == WITH_PASTA
    assert (plan.pay_now, plan.cashback, plan.real_total) == (
        Money.of("505.00"),
        Money.of("50.00"),
        Money.of("455.00"),
    )


def test_an_unverified_coupon_never_justifies_an_extra() -> None:
    coupon = a_coupon(
        "TALVEZ50",
        KABUM,
        amount_off("50.00"),
        minimum=minimum_of("290.00", CouponMinimumBase.WHOLE_ORDER),
        verification=CouponVerification.UNVERIFIED,
    )
    problem = main_item_and_pasta("270.00", "25.00", coupons=[coupon])
    solution = solved(problem)
    plan = plan_of(problem, solution)

    assert solution.allocations == WITHOUT_PASTA
    assert plan.real_total == plan.optimistic_real_total == Money.of("270.00")


def test_the_optimistic_solve_keeps_the_extras_of_the_plan() -> None:
    coupon = a_coupon(
        "TALVEZ50",
        KABUM,
        amount_off("50.00"),
        minimum=minimum_of("290.00", CouponMinimumBase.WHOLE_ORDER),
        verification=CouponVerification.UNVERIFIED,
    )
    problem = main_item_and_pasta("270.00", "25.00", fee="30.00", threshold="290.00", coupons=[coupon])
    solution = solved(problem)
    plan = plan_of(problem, solution)

    assert solution.allocations == WITH_PASTA
    assert solution.optimistic_coupon_uses == (use(KABUM, "TALVEZ50"),)
    assert plan.real_total == Money.of("295.00")
    assert plan.optimistic_real_total == Money.of("245.00")


def test_a_useful_extra_without_a_price_for_the_order_method_cannot_join_it() -> None:
    problem = built_with_coupons(
        [a_line(1, "Cooler", 1, "cooler", cap=0)],
        [
            an_offer("kabum-cooler", "cooler", KABUM, {PaymentMethod.PIX: "270.00"}),
            an_offer("kabum-pasta", "pasta", KABUM, card("25.00")),
        ],
        shipping_with_thresholds((KABUM, "30.00", "290.00")),
        [],
        useful_extras=(PASTA,),
    )
    solution = solved(problem)

    assert solution.allocations == (allocation(1, "kabum-cooler", 1, PaymentMethod.PIX),)
    assert plan_of(problem, solution).real_total == Money.of("300.00")


def test_extras_never_relax_the_demand() -> None:
    problem = built_with_coupons(
        [a_line(1, "Fan", 3, "fan")],
        [
            an_offer("kabum-fan", "fan", KABUM, card("20.00"), stock=2),
            an_offer("k-pasta", "pasta", KABUM, card("5.00")),
        ],
        shipping((KABUM, "0.00")),
        [],
        useful_extras=(PASTA,),
    )

    assert HighsPlanSolver().solve(problem, TIME_LIMIT) == Err(NoFeasiblePlan())


class HighsTimingOutOnTheFewerUnitsSolve(highspy.Highs):
    """Reports a time limit for the fewer-units solve, the only one that passes an objective to minimize."""

    timed_out_solves = 0
    _timed_out = False

    def minimize(self, obj: Any = None) -> highspy.HighsStatus | None:
        if obj is not None:
            self._timed_out = True
            type(self).timed_out_solves += 1
        return super().minimize(obj)

    def getModelStatus(self) -> highspy.HighsModelStatus:  # noqa: N802  # highspy's name
        if self._timed_out:
            return highspy.HighsModelStatus.kTimeLimit
        status: highspy.HighsModelStatus = super().getModelStatus()
        return status


def test_the_first_solution_stands_when_the_fewer_units_solve_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(HighsTimingOutOnTheFewerUnitsSolve, "timed_out_solves", 0)
    monkeypatch.setattr(highspy, "Highs", HighsTimingOutOnTheFewerUnitsSolve)
    problem = main_item_and_pasta("270.00", "25.00", fee="30.00", threshold="290.00")

    solution = solved(problem)

    assert HighsTimingOutOnTheFewerUnitsSolve.timed_out_solves == 1
    assert solution.allocations == WITH_PASTA
    assert solution.proven_optimal is True
    assert plan_of(problem, solution).real_total == Money.of("295.00")


UnpatchedHighs = highspy.Highs


class SolveEnding(Enum):
    AS_SOLVED = auto()
    TIME_LIMIT = auto()
    TIME_LIMIT_WITHOUT_SOLUTION = auto()
    FAILURE = auto()


@dataclass(frozen=True)
class ScriptedSolve:
    """How long a solve takes on the fake clock and how HiGHS reports its end."""

    seconds: float
    ending: SolveEnding = SolveEnding.AS_SOLVED
    without_columns_priced: float | None = None  # bars the already bought units of this price from this solve
    without_offers_priced: float | None = None  # bars every offer of this price from this first solve only


@dataclass
class SolverTimeline:
    """A fake clock moved only by the scripted model building and solves; records the limit each solve received."""

    script: list[ScriptedSolve]
    building_seconds: float = 0.0
    now: float = 1000.0
    time_limits: list[float] = field(default_factory=list)

    def monotonic_seconds(self) -> float:
        return self.now


def solver_following(
    monkeypatch: pytest.MonkeyPatch, *script: ScriptedSolve, building_seconds: float = 0.0
) -> tuple[HighsPlanSolver, SolverTimeline]:
    timeline = SolverTimeline(list(script), building_seconds)

    class ScriptedHighs(UnpatchedHighs):
        def __init__(self) -> None:
            super().__init__()  # type: ignore[no-untyped-call]  # highspy leaves Highs.__init__ unannotated
            self._ending = SolveEnding.AS_SOLVED
            self._barred_columns: dict[int, float] = {}
            timeline.now += timeline.building_seconds

        def minimize(self, obj: Any = None) -> highspy.HighsStatus | None:
            scripted = timeline.script[len(timeline.time_limits)]
            timeline.time_limits.append(float(self.getOptionValue("time_limit")[1]))
            if scripted.without_columns_priced is not None:
                bought = list(self.getSolution().col_value)
                for column, cost in enumerate(self.getLp().col_cost_):
                    if cost == scripted.without_columns_priced and bought[column] > 0.5:
                        self.changeColBounds(column, 0.0, 0.0)
            for column, upper_bound in self._barred_columns.items():
                self.changeColBounds(column, 0.0, upper_bound)
            self._barred_columns = {}
            if scripted.without_offers_priced is not None:
                model = self.getLp()
                for column, cost in enumerate(model.col_cost_):
                    if cost == scripted.without_offers_priced:
                        self._barred_columns[column] = model.col_upper_[column]
                        self.changeColBounds(column, 0.0, 0.0)
            status: highspy.HighsStatus | None = super().minimize(obj)
            self._ending = scripted.ending
            timeline.now += scripted.seconds
            return status

        def getModelStatus(self) -> highspy.HighsModelStatus:  # noqa: N802  # highspy's name
            if self._ending is SolveEnding.FAILURE:
                return highspy.HighsModelStatus.kSolveError
            if self._ending is not SolveEnding.AS_SOLVED:
                return highspy.HighsModelStatus.kTimeLimit
            status: highspy.HighsModelStatus = super().getModelStatus()
            return status

        def getInfo(self) -> Any:  # noqa: N802  # highspy's name
            if self._ending is SolveEnding.TIME_LIMIT_WITHOUT_SOLUTION:
                return SimpleNamespace(primal_solution_status=0)
            return super().getInfo()

    monkeypatch.setattr(highspy, "Highs", ScriptedHighs)
    return HighsPlanSolver(monotonic_seconds=timeline.monotonic_seconds), timeline


def solved_by(solver: HighsPlanSolver, problem: PlanProblem) -> PlanSolution:
    match solver.solve(problem, TIME_LIMIT):
        case Ok(solution):
            return solution
        case Err(failure):
            pytest.fail(f"unexpected solver failure: {failure.message}")


def pasta_pays_off_and_an_unverified_coupon_is_usable() -> PlanProblem:
    coupon = a_coupon("TALVEZ50", KABUM, amount_off("50.00"), verification=CouponVerification.UNVERIFIED)
    return main_item_and_pasta("270.00", "25.00", fee="30.00", threshold="290.00", coupons=[coupon])


def one_of_two_free_extras_is_enough() -> PlanProblem:
    """The first solve buys both extras, which the coupon makes free; the fewer-units solve drops one."""
    return built_with_coupons(
        [a_line(1, "Cooler", 1, "cooler", cap=0)],
        [
            an_offer("kabum-cooler", "cooler", KABUM, card("270.00")),
            an_offer("kabum-pasta", "pasta", KABUM, card("30.00")),
            an_offer("kabum-cabo", "cabo", KABUM, card("30.00")),
        ],
        shipping_with_thresholds((KABUM, "30.00", "290.00")),
        [a_coupon("GRATIS200", KABUM, amount_off("200.00"), eligible=("pasta", "cabo"))],
        useful_extras=(PASTA, useful_extra("Cabo", "cabo")),
    )


def extra_units_in(solution: PlanSolution) -> int:
    return sum(each.units.units for each in solution.allocations if each.line_number is None)


def test_each_solve_gets_only_the_time_the_earlier_ones_left(monkeypatch: pytest.MonkeyPatch) -> None:
    solver, timeline = solver_following(monkeypatch, ScriptedSolve(3.0), ScriptedSolve(1.0), ScriptedSolve(0.1))
    solution = solved_by(solver, pasta_pays_off_and_an_unverified_coupon_is_usable())

    assert timeline.time_limits == pytest.approx([4.5, 1.5, 1.0])
    assert solution.allocations == WITH_PASTA
    assert solution.optimistic_coupon_uses == (use(KABUM, "TALVEZ50"),)
    assert solution.proven_optimal is True


def test_the_time_spent_building_models_counts_against_the_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    solver, timeline = solver_following(
        monkeypatch, ScriptedSolve(1.0), ScriptedSolve(1.0), ScriptedSolve(0.1), building_seconds=0.5
    )
    solved_by(solver, pasta_pays_off_and_an_unverified_coupon_is_usable())

    assert timeline.time_limits == pytest.approx([4.0, 3.0, 2.0])


def test_the_reserve_is_a_tenth_of_the_given_time_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    solver, timeline = solver_following(monkeypatch, ScriptedSolve(1.0))
    solver.solve(fans(2, 0, "30.00"), timedelta(seconds=20))

    assert timeline.time_limits == pytest.approx([18.0])


def test_every_call_of_solve_starts_a_new_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    solver, timeline = solver_following(monkeypatch, ScriptedSolve(4.0), ScriptedSolve(4.0))
    problem = fans(2, 0, "30.00")
    solved_by(solver, problem)
    solved_by(solver, problem)

    assert timeline.time_limits == pytest.approx([4.5, 4.5])


@pytest.mark.parametrize("first_solve_seconds", [4.5, 2.0], ids=["budget used up", "time still left"])
def test_a_timed_out_first_solution_stands_without_a_fewer_units_solve(
    monkeypatch: pytest.MonkeyPatch, first_solve_seconds: float
) -> None:
    solver, timeline = solver_following(monkeypatch, ScriptedSolve(first_solve_seconds, SolveEnding.TIME_LIMIT))
    problem = one_of_two_free_extras_is_enough()
    solution = solved_by(solver, problem)

    assert timeline.time_limits == pytest.approx([4.5])
    assert solution.proven_optimal is False
    assert extra_units_in(solution) == 2
    assert plan_of(problem, solution).real_total == Money.of("270.00")


@pytest.mark.parametrize(("first_solve_seconds", "reserved_seconds"), [(4.5, 0.5), (4.7, 0.3)])
def test_the_optimistic_solve_runs_in_the_reserve_after_a_timed_out_first_solve(
    monkeypatch: pytest.MonkeyPatch, first_solve_seconds: float, reserved_seconds: float
) -> None:
    solver, timeline = solver_following(
        monkeypatch, ScriptedSolve(first_solve_seconds, SolveEnding.TIME_LIMIT), ScriptedSolve(0.1)
    )
    problem = pasta_pays_off_and_an_unverified_coupon_is_usable()
    solution = solved_by(solver, problem)
    plan = plan_of(problem, solution)

    assert timeline.time_limits == pytest.approx([4.5, reserved_seconds])
    assert solution.proven_optimal is False
    assert solution.optimistic_coupon_uses == (use(KABUM, "TALVEZ50"),)
    assert (plan.real_total, plan.optimistic_real_total) == (Money.of("295.00"), Money.of("245.00"))


@pytest.mark.parametrize(
    ("fewer_units_ending", "expected_extra_units"),
    [
        (SolveEnding.AS_SOLVED, 1),
        (SolveEnding.TIME_LIMIT, 1),
        (SolveEnding.TIME_LIMIT_WITHOUT_SOLUTION, 2),
        (SolveEnding.FAILURE, 2),
    ],
)
def test_the_fewer_units_solution_is_used_only_when_valid(
    monkeypatch: pytest.MonkeyPatch, fewer_units_ending: SolveEnding, expected_extra_units: int
) -> None:
    solver, timeline = solver_following(monkeypatch, ScriptedSolve(1.0), ScriptedSolve(3.5, fewer_units_ending))
    problem = one_of_two_free_extras_is_enough()
    solution = solved_by(solver, problem)

    assert timeline.time_limits == pytest.approx([4.5, 3.5])
    assert extra_units_in(solution) == expected_extra_units
    assert solution.proven_optimal is True
    assert plan_of(problem, solution).real_total == Money.of("270.00")


def test_a_timed_out_fewer_units_solution_with_as_many_units_is_not_used(monkeypatch: pytest.MonkeyPatch) -> None:
    # Either extra reaches the threshold; the scripted second solve must pick the one the first solve did not.
    problem = built_with_coupons(
        [a_line(1, "Cooler", 1, "cooler", cap=0)],
        [
            an_offer("kabum-cooler", "cooler", KABUM, card("270.00")),
            an_offer("kabum-pasta", "pasta", KABUM, card("25.00")),
            an_offer("kabum-cabo", "cabo", KABUM, card("25.00")),
        ],
        shipping_with_thresholds((KABUM, "30.00", "290.00")),
        [],
        useful_extras=(PASTA, useful_extra("Cabo", "cabo")),
    )

    def solution_when_the_second_solve_ends(ending: SolveEnding) -> PlanSolution:
        second_solve = ScriptedSolve(3.5, ending, without_columns_priced=25.0)
        solver, _ = solver_following(monkeypatch, ScriptedSolve(1.0), second_solve)
        return solved_by(solver, problem)

    first = solution_when_the_second_solve_ends(SolveEnding.FAILURE)
    other = solution_when_the_second_solve_ends(SolveEnding.AS_SOLVED)
    timed_out = solution_when_the_second_solve_ends(SolveEnding.TIME_LIMIT)

    assert extra_units_in(first) == extra_units_in(other) == 1
    assert first.allocations != other.allocations
    assert timed_out == first
    assert timed_out.proven_optimal is True


def test_the_fewer_units_solve_is_skipped_when_a_proven_first_solve_left_no_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    solver, timeline = solver_following(monkeypatch, ScriptedSolve(4.6))
    solution = solved_by(solver, one_of_two_free_extras_is_enough())

    assert timeline.time_limits == pytest.approx([4.5])
    assert extra_units_in(solution) == 2
    assert solution.proven_optimal is True


def test_a_first_solve_that_times_out_without_a_solution_gives_up(monkeypatch: pytest.MonkeyPatch) -> None:
    solver, timeline = solver_following(monkeypatch, ScriptedSolve(4.5, SolveEnding.TIME_LIMIT_WITHOUT_SOLUTION))
    result = solver.solve(pasta_pays_off_and_an_unverified_coupon_is_usable(), TIME_LIMIT)

    assert isinstance(result, Err)
    assert isinstance(result.error, SolverGaveUp)
    assert len(timeline.time_limits) == 1


@pytest.mark.parametrize("building_seconds", [4.5, 6.0], ids=["nothing left", "already late"])
def test_the_solver_gives_up_without_solving_when_building_used_up_the_budget(
    monkeypatch: pytest.MonkeyPatch, building_seconds: float
) -> None:
    solver, timeline = solver_following(monkeypatch, building_seconds=building_seconds)
    result = solver.solve(pasta_pays_off_and_an_unverified_coupon_is_usable(), TIME_LIMIT)

    assert isinstance(result, Err)
    assert isinstance(result.error, SolverGaveUp)
    assert timeline.time_limits == []


@pytest.mark.parametrize(
    ("script", "expected_time_limits"),
    [
        ((ScriptedSolve(5.0, SolveEnding.TIME_LIMIT),), [4.5]),
        ((ScriptedSolve(5.2, SolveEnding.TIME_LIMIT),), [4.5]),
        ((ScriptedSolve(4.5, SolveEnding.TIME_LIMIT), ScriptedSolve(0.5, SolveEnding.FAILURE)), [4.5, 0.5]),
        (
            (
                ScriptedSolve(4.5, SolveEnding.TIME_LIMIT),
                ScriptedSolve(0.5, SolveEnding.TIME_LIMIT_WITHOUT_SOLUTION),
            ),
            [4.5, 0.5],
        ),
    ],
    ids=["no time left", "stopped late", "the solve fails", "the solve finds nothing in time"],
)
def test_the_optimistic_total_equals_the_primary_one_without_an_optimistic_solution(
    monkeypatch: pytest.MonkeyPatch, script: tuple[ScriptedSolve, ...], expected_time_limits: list[float]
) -> None:
    solver, timeline = solver_following(monkeypatch, *script)
    problem = pasta_pays_off_and_an_unverified_coupon_is_usable()
    solution = solved_by(solver, problem)
    plan = plan_of(problem, solution)

    assert timeline.time_limits == pytest.approx(expected_time_limits)
    assert solution.optimistic_coupon_uses is None
    assert plan.optimistic_real_total == plan.real_total == Money.of("295.00")


def fifty_lines_and_five_hundred_offers() -> tuple[list[Line], list[Offer], tuple[ShippingRule, ...]]:
    draw = random.Random(1)
    groups = [OrderGroup(f"Fonte {number}") for number in range(8)]
    lines = [a_line(number, f"Item {number}", draw.randint(1, 4), f"item-{number}") for number in range(1, 51)]
    offers = []
    for line in lines:
        base_price = draw.choice([15, 40, 120, 400, 900])
        for number in range(10):
            price = base_price * draw.uniform(0.85, 1.15)
            prices = pix_and_card(f"{price * 0.92:.2f}", f"{price:.2f}")
            product = line.accepted_products[0].value
            offers.append(an_offer(f"{product}-{number}", product, draw.choice(groups), prices))
    rules = shipping_with_thresholds(
        *((group, f"{draw.randint(15, 60)}.00", draw.choice(["299.00", "999.00", "2999.00"])) for group in groups)
    )
    return lines, offers, rules


def test_fifty_lines_and_five_hundred_offers_with_thresholds_are_solved_within_the_target() -> None:
    problem = built(*fifty_lines_and_five_hundred_offers())

    started_at = time.perf_counter()
    solution = solved(problem)
    elapsed_seconds = time.perf_counter() - started_at

    assert len(problem.offers) == 500
    assert solution.proven_optimal is True
    assert elapsed_seconds < TIME_LIMIT.total_seconds()


DEADLINE = date(2027, 1, 15)


def days_after(days: int) -> date:
    return DEADLINE + timedelta(days=days)


def lateness_of(problem: PlanProblem, solution: PlanSolution) -> tuple[int, int]:
    """The maximum lateness and the late units of a solution, as the plan reports them."""
    late_items = plan_of(problem, solution).late_items
    return max((late.days_late for late in late_items), default=0), sum(late.quantity.units for late in late_items)


FREE_EVERYWHERE = shipping((KABUM, "0.00"), (PICHAU, "0.00"), (TERABYTE, "0.00"))


@pytest.mark.parametrize("on_time_price", ["301.00", "90000.00"])
def test_an_on_time_plan_wins_at_any_price(on_time_price: str) -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD", 1, "ssd")],
        [
            an_offer("kabum-ssd", "ssd", KABUM, card(on_time_price), arrives=DEADLINE),
            an_offer("pichau-ssd", "ssd", PICHAU, card("300.00"), arrives=days_after(1)),
        ],
        FREE_EVERYWHERE,
        [],
        deadline=DEADLINE,
    )
    solution = solved(problem)

    assert solution.allocations == (allocation(1, "kabum-ssd", 1),)
    assert solution.proven_optimal is True
    assert plan_of(problem, solution).deadline_met is True


def test_a_line_is_split_over_the_on_time_offers_instead_of_buying_a_cheaper_late_one() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD", 2, "ssd")],
        [
            an_offer("kabum-ssd", "ssd", KABUM, card("400.00"), stock=1, arrives=days_after(-1)),
            an_offer("pichau-ssd", "ssd", PICHAU, card("410.00"), stock=1, arrives=DEADLINE),
            an_offer("terabyte-ssd", "ssd", TERABYTE, card("100.00"), arrives=days_after(1)),
        ],
        FREE_EVERYWHERE,
        [],
        deadline=DEADLINE,
    )

    assert solved(problem).allocations == (allocation(1, "kabum-ssd", 1), allocation(1, "pichau-ssd", 1))


@pytest.mark.parametrize("arrivals", [(None, None), (days_after(-5), days_after(30))], ids=["undated", "dated"])
def test_without_a_deadline_arrivals_do_not_change_the_plan(arrivals: tuple[date | None, date | None]) -> None:
    kabum_arrival, pichau_arrival = arrivals
    problem = built(
        [a_line(1, "SSD", 1, "ssd")],
        [
            an_offer("kabum-ssd", "ssd", KABUM, card("400.00"), arrives=kabum_arrival),
            an_offer("pichau-ssd", "ssd", PICHAU, card("350.00"), arrives=pichau_arrival),
        ],
        FREE_EVERYWHERE,
    )
    solution = solved(problem)

    assert solution.allocations == (allocation(1, "pichau-ssd", 1),)
    assert plan_of(problem, solution).deadline_met is None


def test_the_least_late_gpu_is_bought_with_the_on_time_ssd() -> None:
    problem = built_with_coupons(
        [a_line(1, "RTX 5070", 1, "rtx"), a_line(2, "SSD", 1, "ssd")],
        [
            an_offer("pichau-rtx", "rtx", PICHAU, card("2700.00"), arrives=days_after(3)),
            an_offer("terabyte-rtx", "rtx", TERABYTE, card("2600.00"), arrives=days_after(5)),
            an_offer("kabum-ssd", "ssd", KABUM, card("400.00"), arrives=days_after(-1)),
            an_offer("pichau-ssd", "ssd", PICHAU, card("350.00"), arrives=days_after(2)),
        ],
        FREE_EVERYWHERE,
        [],
        deadline=DEADLINE,
    )
    solution = solved(problem)

    assert solution.allocations == (allocation(1, "pichau-rtx", 1), allocation(2, "kabum-ssd", 1))
    assert solution.proven_optimal is True
    assert lateness_of(problem, solution) == (3, 1)
    assert plan_of(problem, solution).real_total == Money.of("3100.00")


def kabum_cannot_mix_card_and_pix() -> PlanProblem:
    """Every line has an on-time offer, but one Kabum order cannot pay lines 1 and 2 by card and line 3 by PIX."""
    lines = [a_line(number, f"Item {number}", 1, f"item-{number}") for number in (1, 2, 3)]
    pix_only = {PaymentMethod.PIX: "100.00"}
    return built_with_coupons(
        lines,
        [
            an_offer("kabum-1", "item-1", KABUM, card("100.00"), arrives=DEADLINE),
            an_offer("kabum-2", "item-2", KABUM, card("100.00"), arrives=DEADLINE),
            an_offer("kabum-3", "item-3", KABUM, pix_only, arrives=DEADLINE),
            an_offer("pichau-1", "item-1", PICHAU, card("222.00"), arrives=days_after(2)),
            an_offer("pichau-2", "item-2", PICHAU, card("222.00"), arrives=days_after(2)),
            an_offer("pichau-3", "item-3", PICHAU, card("90.00"), arrives=days_after(5)),
        ],
        FREE_EVERYWHERE,
        [],
        deadline=DEADLINE,
    )


TWO_UNITS_TWO_DAYS_LATE = (
    allocation(1, "pichau-1", 1),
    allocation(2, "pichau-2", 1),
    allocation(3, "kabum-3", 1, PaymentMethod.PIX),
)
ONE_UNIT_FIVE_DAYS_LATE = (allocation(1, "kabum-1", 1), allocation(2, "kabum-2", 1), allocation(3, "pichau-3", 1))


def test_a_lower_maximum_lateness_beats_fewer_late_units_and_a_lower_price() -> None:
    problem = kabum_cannot_mix_card_and_pix()
    solution = solved(problem)

    assert solution.allocations == TWO_UNITS_TWO_DAYS_LATE
    assert solution.proven_optimal is True
    assert lateness_of(problem, solution) == (2, 2)


KABUM_COUPON = a_coupon("KABUM60", KABUM, amount_off("60.00"))


@pytest.mark.parametrize(
    ("kabum_fee", "coupons", "cashback_rules", "expected_offer", "expected_real_total"),
    [
        ("0.00", [], (), "kabum-rtx", "1000.00"),
        ("50.00", [], (), "pichau-rtx", "1040.00"),
        ("50.00", [KABUM_COUPON], (), "kabum-rtx", "990.00"),
        ("50.00", [], (a_cashback_rule("Kabum", "5"),), "kabum-rtx", "1000.00"),
    ],
    ids=["price", "shipping", "coupon", "cashback"],
)
def test_between_equally_late_offers_the_lower_real_total_wins(
    kabum_fee: str,
    coupons: list[Coupon],
    cashback_rules: tuple[CashbackRule, ...],
    expected_offer: str,
    expected_real_total: str,
) -> None:
    problem = built_with_coupons(
        [a_line(1, "RTX 5070", 1, "rtx")],
        [
            an_offer("kabum-rtx", "rtx", KABUM, card("1000.00"), arrives=days_after(3)),
            an_offer("pichau-rtx", "rtx", PICHAU, card("1040.00"), arrives=days_after(3)),
            an_offer("terabyte-rtx", "rtx", TERABYTE, card("500.00"), arrives=days_after(4)),
        ],
        shipping((KABUM, kabum_fee), (PICHAU, "0.00"), (TERABYTE, "0.00")),
        coupons,
        cashback_rules=cashback_rules,
        deadline=DEADLINE,
    )
    solution = solved(problem)

    assert solution.allocations == (allocation(1, expected_offer, 1),)
    assert plan_of(problem, solution).real_total == Money.of(expected_real_total)


def test_the_on_time_stock_is_bought_before_any_late_unit() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD", 2, "ssd")],
        [
            an_offer("kabum-ssd", "ssd", KABUM, card("900.00"), stock=1, arrives=DEADLINE),
            an_offer("pichau-ssd", "ssd", PICHAU, card("300.00"), arrives=days_after(2)),
        ],
        FREE_EVERYWHERE,
        [],
        deadline=DEADLINE,
    )
    solution = solved(problem)

    assert solution.allocations == (allocation(1, "kabum-ssd", 1), allocation(1, "pichau-ssd", 1))
    assert lateness_of(problem, solution) == (2, 1)


def late_cooler_and_pasta(pasta_arrives: date) -> PlanProblem:
    """The pasta reaches the free-shipping threshold, which lowers the real total from 300.00 to 295.00."""
    return built_with_coupons(
        [a_line(1, "Cooler", 1, "cooler", cap=0)],
        [
            an_offer("kabum-cooler", "cooler", KABUM, card("270.00"), arrives=days_after(3)),
            an_offer("kabum-pasta", "pasta", KABUM, card("25.00"), arrives=pasta_arrives),
        ],
        shipping_with_thresholds((KABUM, "30.00", "290.00")),
        [],
        useful_extras=(PASTA,),
        deadline=DEADLINE,
    )


@pytest.mark.parametrize(
    ("pasta_arrives", "expected_allocations", "expected_real_total"),
    [
        (DEADLINE, WITH_PASTA, "295.00"),
        (days_after(1), WITHOUT_PASTA, "300.00"),
        (days_after(3), WITHOUT_PASTA, "300.00"),
    ],
    ids=["on time", "late", "as late as the plan"],
)
def test_a_late_plan_buys_useful_extras_only_when_they_arrive_on_time(
    pasta_arrives: date, expected_allocations: tuple[Allocation, ...], expected_real_total: str
) -> None:
    problem = late_cooler_and_pasta(pasta_arrives)
    solution = solved(problem)

    assert solution.allocations == expected_allocations
    assert solution.proven_optimal is True
    assert lateness_of(problem, solution) == (3, 1)
    assert plan_of(problem, solution).real_total == Money.of(expected_real_total)


def test_an_on_time_plan_skips_a_late_useful_extra_that_would_pay_off() -> None:
    problem = built_with_coupons(
        [a_line(1, "Cooler", 1, "cooler", cap=0)],
        [
            an_offer("kabum-cooler", "cooler", KABUM, card("270.00"), arrives=DEADLINE),
            an_offer("kabum-pasta", "pasta", KABUM, card("25.00"), arrives=days_after(1)),
        ],
        shipping_with_thresholds((KABUM, "30.00", "290.00")),
        [],
        useful_extras=(PASTA,),
        deadline=DEADLINE,
    )

    assert solved(problem).allocations == WITHOUT_PASTA


@pytest.mark.parametrize(
    ("arrives", "expected_units", "expected_real_total"),
    [(DEADLINE, 3, "60.00"), (days_after(2), 2, "70.00")],
    ids=["on time", "late"],
)
def test_an_extra_unit_that_would_arrive_late_is_not_bought_although_it_pays_off(
    arrives: date, expected_units: int, expected_real_total: str
) -> None:
    problem = built_with_coupons(
        [a_line(1, "Fan", 2, "fan")],
        [an_offer("kabum-fan", "fan", KABUM, card("20.00"), arrives=arrives)],
        shipping_with_thresholds((KABUM, "30.00", "60.00")),
        [],
        deadline=DEADLINE,
    )
    solution = solved(problem)

    assert solution.allocations == (allocation(1, "kabum-fan", expected_units),)
    assert plan_of(problem, solution).real_total == Money.of(expected_real_total)


def test_demand_beyond_every_dated_offer_has_no_feasible_plan() -> None:
    problem = built_with_coupons(
        [a_line(1, "SSD", 3, "ssd")],
        [
            an_offer("kabum-ssd", "ssd", KABUM, card("400.00"), stock=1, arrives=DEADLINE),
            an_offer("pichau-ssd", "ssd", PICHAU, card("300.00"), stock=1, arrives=days_after(2)),
            an_offer("terabyte-ssd", "ssd", TERABYTE, card("200.00")),
        ],
        FREE_EVERYWHERE,
        [],
        deadline=DEADLINE,
    )

    assert HighsPlanSolver().solve(problem, TIME_LIMIT) == Err(NoFeasiblePlan())


def test_the_optimistic_solve_of_a_late_plan_keeps_its_late_items() -> None:
    # With the coupon Terabyte would be cheaper, but it is unverified and arrives as late as Pichau.
    coupons = [
        a_coupon("TERA200", TERABYTE, amount_off("200.00"), verification=CouponVerification.UNVERIFIED),
        a_coupon("PICH50", PICHAU, amount_off("50.00"), verification=CouponVerification.UNVERIFIED),
    ]
    problem = built_with_coupons(
        [a_line(1, "RTX 5070", 1, "rtx")],
        [
            an_offer("pichau-rtx", "rtx", PICHAU, card("1000.00"), arrives=days_after(3)),
            an_offer("terabyte-rtx", "rtx", TERABYTE, card("1010.00"), arrives=days_after(3)),
        ],
        FREE_EVERYWHERE,
        coupons,
        deadline=DEADLINE,
    )
    solution = solved(problem)
    plan = plan_of(problem, solution)

    assert solution.allocations == (allocation(1, "pichau-rtx", 1),)
    assert solution.optimistic_coupon_uses == (use(PICHAU, "PICH50"),)
    assert (plan.real_total, plan.optimistic_real_total) == (Money.of("1000.00"), Money.of("950.00"))
    assert lateness_of(problem, solution) == (3, 1)


def cheapest_least_late_by_brute_force(problem: PlanProblem) -> tuple[int, int, Money] | None:
    """The lowest (maximum lateness, late units, real total) over every valid plan; for tiny problems only."""

    def ways_to_buy(line: Line, methods: dict[OrderGroup, PaymentMethod]) -> list[tuple[Allocation, ...]]:
        offers = [
            offer for offer in problem.candidate_offers_for(line) if methods[offer.order_group] in offer.unit_prices
        ]
        most_units = line.quantity.units + line.extra_units_cap
        choices = [range(min(offer.available_units or most_units, most_units) + 1) for offer in offers]
        return [
            tuple(
                Allocation(line.line_number, offer.offer_id, methods[offer.order_group], Quantity(count))
                for offer, count in zip(offers, counts, strict=True)
                if count
            )
            for counts in itertools.product(*choices)
            if line.quantity.units <= sum(counts) <= most_units
        ]

    groups = problem.order_groups()
    scores = []
    for chosen in itertools.product((PaymentMethod.PIX, PaymentMethod.CARD), repeat=len(groups)):
        methods = dict(zip(groups, chosen, strict=True))
        for parts in itertools.product(*(ways_to_buy(line, methods) for line in problem.lines)):
            allocations = tuple(itertools.chain.from_iterable(parts))
            days = [problem.days_late(problem.offer(each.offer_id)) for each in allocations]
            late_units = sum(each.units.units for each, late in zip(allocations, days, strict=True) if late)
            scores.append((max(days), late_units, pay_now(problem, PlanSolution(allocations, True)).amount))
    if not scores:
        return None
    lateness, units, total = min(scores)
    return lateness, units, Money(total)


@pytest.mark.parametrize("seed", range(40))
def test_random_small_problems_match_an_exhaustive_search(seed: int) -> None:
    draw = random.Random(seed)
    groups = (KABUM, PICHAU)
    lines = [a_line(number, f"Item {number}", draw.randint(1, 2), f"item-{number}") for number in (1, 2, 3)]
    offers = []
    for line, number in itertools.product(lines, range(3)):
        price = draw.randint(10, 60)
        prices = draw.choice(
            [card(f"{price}.00"), {PaymentMethod.PIX: f"{price}.00"}, pix_and_card(f"{price}.00", "61")]
        )
        product = line.accepted_products[0].value
        arrives = days_after(draw.choice([-1, 0, 1, 2, 4]))
        stock = draw.choice([1, 2, None])
        offers.append(
            an_offer(f"{product}-{number}", product, draw.choice(groups), prices, stock=stock, arrives=arrives)
        )
    rules = shipping_with_thresholds((KABUM, "15.00", "100.00"), (PICHAU, "9.00", "80.00"))
    problem = built_with_coupons(lines, offers, rules, [], deadline=DEADLINE)

    expected = cheapest_least_late_by_brute_force(problem)
    result = HighsPlanSolver().solve(problem, TIME_LIMIT)

    if expected is None:
        assert result == Err(NoFeasiblePlan())
    else:
        assert isinstance(result, Ok)
        solution = result.value
        assert solution.proven_optimal is True
        assert (*lateness_of(problem, solution), plan_of(problem, solution).real_total) == expected


NO_SOLUTION_ENDINGS = [SolveEnding.TIME_LIMIT_WITHOUT_SOLUTION, SolveEnding.FAILURE]


def test_the_lateness_solves_share_half_of_the_time_left_when_the_fallback_starts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    solver, timeline = solver_following(
        monkeypatch, ScriptedSolve(1.0), ScriptedSolve(0.5), ScriptedSolve(0.25), ScriptedSolve(0.1)
    )
    solution = solved_by(solver, kabum_cannot_mix_card_and_pix())

    assert timeline.time_limits == pytest.approx([4.5, 1.75, 1.25, 2.75])
    assert solution.allocations == TWO_UNITS_TWO_DAYS_LATE
    assert solution.proven_optimal is True


@pytest.mark.parametrize("on_time_stock", [None, 1], ids=["no on-time offer", "too little on-time stock"])
def test_the_on_time_solve_is_skipped_when_it_cannot_succeed(
    monkeypatch: pytest.MonkeyPatch, on_time_stock: int | None
) -> None:
    offers = [an_offer("pichau-ssd", "ssd", PICHAU, card("300.00"), arrives=days_after(2))]
    if on_time_stock is not None:
        offers.append(an_offer("kabum-ssd", "ssd", KABUM, card("400.00"), stock=on_time_stock, arrives=DEADLINE))
    problem = built_with_coupons([a_line(1, "SSD", 2, "ssd")], offers, FREE_EVERYWHERE, [], deadline=DEADLINE)
    solver, timeline = solver_following(monkeypatch, ScriptedSolve(0.5), ScriptedSolve(0.25), ScriptedSolve(0.1))
    solution = solved_by(solver, problem)

    assert timeline.time_limits == pytest.approx([2.25, 1.75, 3.75])
    assert lateness_of(problem, solution) == (2, 2 - (on_time_stock or 0))


def test_a_deadline_every_offer_meets_adds_no_solves(monkeypatch: pytest.MonkeyPatch) -> None:
    solver, timeline = solver_following(monkeypatch, ScriptedSolve(1.0))
    problem = built_with_coupons(
        [a_line(1, "SSD", 1, "ssd")],
        [an_offer("kabum-ssd", "ssd", KABUM, card("400.00"), arrives=DEADLINE)],
        FREE_EVERYWHERE,
        [],
        deadline=DEADLINE,
    )
    solved_by(solver, problem)

    assert timeline.time_limits == pytest.approx([4.5])


def test_too_little_stock_without_late_offers_fails_after_one_solve(monkeypatch: pytest.MonkeyPatch) -> None:
    solver, timeline = solver_following(monkeypatch, ScriptedSolve(1.0))
    problem = built_with_coupons(
        [a_line(1, "SSD", 2, "ssd")],
        [an_offer("kabum-ssd", "ssd", KABUM, card("400.00"), stock=1, arrives=DEADLINE)],
        FREE_EVERYWHERE,
        [],
        deadline=DEADLINE,
    )

    assert solver.solve(problem, TIME_LIMIT) == Err(NoFeasiblePlan())
    assert len(timeline.time_limits) == 1


@pytest.mark.parametrize("deadline", [None, DEADLINE])
def test_an_infeasible_problem_without_late_offers_is_not_solved_again(
    monkeypatch: pytest.MonkeyPatch, deadline: date | None
) -> None:
    solver, timeline = solver_following(monkeypatch, ScriptedSolve(1.0))
    card_and_pix_only_at_one_source = built_with_coupons(
        [a_line(1, "SSD", 1, "ssd"), a_line(2, "Cabo", 1, "cabo")],
        [
            an_offer("kabum-ssd", "ssd", KABUM, card("400.00"), arrives=DEADLINE),
            an_offer("kabum-cabo", "cabo", KABUM, {PaymentMethod.PIX: "20.00"}, arrives=DEADLINE),
        ],
        FREE_EVERYWHERE,
        [],
        deadline=deadline,
    )

    assert solver.solve(card_and_pix_only_at_one_source, TIME_LIMIT) == Err(NoFeasiblePlan())
    assert timeline.time_limits == pytest.approx([4.5])


def test_late_offers_without_a_deadline_add_no_solves(monkeypatch: pytest.MonkeyPatch) -> None:
    solver, timeline = solver_following(monkeypatch, ScriptedSolve(1.0))
    offers = [an_offer("kabum-ssd", "ssd", KABUM, card("400.00"), arrives=days_after(9))]
    solved_by(solver, built([a_line(1, "SSD", 1, "ssd")], offers, FREE_EVERYWHERE))

    assert timeline.time_limits == pytest.approx([4.5])


def test_an_on_time_plan_found_without_proof_stands(monkeypatch: pytest.MonkeyPatch) -> None:
    solver, timeline = solver_following(monkeypatch, ScriptedSolve(2.0, SolveEnding.TIME_LIMIT))
    problem = built_with_coupons(
        [a_line(1, "SSD", 1, "ssd")],
        [
            an_offer("kabum-ssd", "ssd", KABUM, card("400.00"), arrives=DEADLINE),
            an_offer("pichau-ssd", "ssd", PICHAU, card("300.00"), arrives=days_after(1)),
        ],
        FREE_EVERYWHERE,
        [],
        deadline=DEADLINE,
    )
    solution = solved_by(solver, problem)

    assert len(timeline.time_limits) == 1
    assert solution.allocations == (allocation(1, "kabum-ssd", 1),)
    assert solution.proven_optimal is False


@pytest.mark.parametrize("ending", NO_SOLUTION_ENDINGS)
def test_an_on_time_solve_without_a_plan_or_a_proof_gives_up_instead_of_falling_back(
    monkeypatch: pytest.MonkeyPatch, ending: SolveEnding
) -> None:
    solver, timeline = solver_following(monkeypatch, ScriptedSolve(1.0, ending))
    result = solver.solve(kabum_cannot_mix_card_and_pix(), TIME_LIMIT)

    assert isinstance(result, Err)
    assert isinstance(result.error, SolverGaveUp)
    assert len(timeline.time_limits) == 1


def test_a_maximum_lateness_found_without_proof_becomes_the_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    # Without the 222.00 offers the first lateness solve finds only a plan 5 days late, and reports a time limit.
    solver, timeline = solver_following(
        monkeypatch,
        ScriptedSolve(1.0),
        ScriptedSolve(1.0, SolveEnding.TIME_LIMIT, without_offers_priced=222.0),
        ScriptedSolve(0.25),
        ScriptedSolve(0.1),
    )
    problem = kabum_cannot_mix_card_and_pix()
    solution = solved_by(solver, problem)

    assert timeline.time_limits == pytest.approx([4.5, 1.75, 0.75, 2.25])
    assert solution.allocations == ONE_UNIT_FIVE_DAYS_LATE
    assert solution.proven_optimal is False
    assert lateness_of(problem, solution) == (5, 1)


@pytest.mark.parametrize("ending", NO_SOLUTION_ENDINGS)
def test_the_solver_gives_up_when_the_maximum_lateness_solve_finds_nothing(
    monkeypatch: pytest.MonkeyPatch, ending: SolveEnding
) -> None:
    solver, timeline = solver_following(monkeypatch, ScriptedSolve(1.0), ScriptedSolve(1.75, ending))
    result = solver.solve(kabum_cannot_mix_card_and_pix(), TIME_LIMIT)

    assert isinstance(result, Err)
    assert isinstance(result.error, SolverGaveUp)
    assert len(timeline.time_limits) == 2


@pytest.mark.parametrize("ending", NO_SOLUTION_ENDINGS)
def test_the_real_total_is_still_minimized_when_the_late_units_solve_finds_nothing(
    monkeypatch: pytest.MonkeyPatch, ending: SolveEnding
) -> None:
    solver, timeline = solver_following(
        monkeypatch, ScriptedSolve(1.0), ScriptedSolve(0.5), ScriptedSolve(1.25, ending), ScriptedSolve(0.1)
    )
    solution = solved_by(solver, kabum_cannot_mix_card_and_pix())

    assert timeline.time_limits == pytest.approx([4.5, 1.75, 1.25, 1.75])
    assert solution.allocations == TWO_UNITS_TWO_DAYS_LATE
    assert solution.proven_optimal is False


def test_the_late_units_solve_is_skipped_when_the_lateness_share_is_used_up(monkeypatch: pytest.MonkeyPatch) -> None:
    solver, timeline = solver_following(
        monkeypatch, ScriptedSolve(1.0), ScriptedSolve(1.75, SolveEnding.TIME_LIMIT), ScriptedSolve(0.1)
    )
    solution = solved_by(solver, kabum_cannot_mix_card_and_pix())

    assert timeline.time_limits == pytest.approx([4.5, 1.75, 1.75])
    assert solution.allocations == TWO_UNITS_TWO_DAYS_LATE
    assert solution.proven_optimal is False


@pytest.mark.parametrize(
    "script",
    [
        *(
            (ScriptedSolve(0.5), ScriptedSolve(0.25), ScriptedSolve(3.75, ending))
            for ending in (SolveEnding.TIME_LIMIT_WITHOUT_SOLUTION, SolveEnding.FAILURE)
        ),
        (ScriptedSolve(0.5), ScriptedSolve(4.0)),
    ],
    ids=["finds nothing in time", "fails", "no time left"],
)
def test_the_least_late_plan_stands_without_extras_when_the_real_total_solve_finds_nothing(
    monkeypatch: pytest.MonkeyPatch, script: tuple[ScriptedSolve, ...]
) -> None:
    solver, timeline = solver_following(monkeypatch, *script)
    problem = late_cooler_and_pasta(DEADLINE)
    solution = solved_by(solver, problem)

    assert len(timeline.time_limits) == len(script)
    assert solution.allocations == WITHOUT_PASTA
    assert solution.proven_optimal is False
    assert lateness_of(problem, solution) == (3, 1)


def test_a_late_plan_also_drops_the_extras_that_save_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    problem = built_with_coupons(
        [a_line(1, "Cooler", 1, "cooler", cap=0)],
        [
            an_offer("kabum-cooler", "cooler", KABUM, card("270.00"), arrives=days_after(3)),
            an_offer("kabum-pasta", "pasta", KABUM, card("30.00"), arrives=DEADLINE),
            an_offer("kabum-cabo", "cabo", KABUM, card("30.00"), arrives=DEADLINE),
        ],
        shipping_with_thresholds((KABUM, "30.00", "290.00")),
        [a_coupon("GRATIS200", KABUM, amount_off("200.00"), eligible=("pasta", "cabo"))],
        useful_extras=(PASTA, useful_extra("Cabo", "cabo")),
        deadline=DEADLINE,
    )
    solver, timeline = solver_following(monkeypatch, *(ScriptedSolve(0.5) for _ in range(4)))
    solution = solved_by(solver, problem)

    assert timeline.time_limits == pytest.approx([2.25, 1.75, 3.5, 3.0])
    assert extra_units_in(solution) == 1
    assert solution.proven_optimal is True
    assert plan_of(problem, solution).real_total == Money.of("270.00")


@pytest.mark.parametrize("on_time_is_possible", [False, True], ids=["impossible deadline", "possible deadline"])
def test_fifty_lines_and_five_hundred_offers_with_a_deadline_are_solved_within_the_target(
    on_time_is_possible: bool,
) -> None:
    lines, offers, rules = fifty_lines_and_five_hundred_offers()
    draw = random.Random(2)
    days_late = {offer.offer_id: draw.randint(-5, 15) for offer in offers}
    offers_by_line = {line: [offer for offer in offers if line.accepts(offer)] for line in lines}
    for number, line_offers in enumerate(offers_by_line.values()):
        if on_time_is_possible or number >= 5:
            days_late[line_offers[0].offer_id] = 0
        else:
            days_late |= {offer.offer_id: draw.randint(1, 15) for offer in line_offers}
    dated_offers = [replace(offer, expected_arrival=days_after(days_late[offer.offer_id])) for offer in offers]
    problem = built_with_coupons(lines, dated_offers, rules, [], deadline=DEADLINE)
    # Stock is unlimited and every offer takes both payment methods, so each line's least lateness is reachable.
    least_days = {
        line: max(0, min(days_late[offer.offer_id] for offer in line_offers))
        for line, line_offers in offers_by_line.items()
    }

    started_at = time.perf_counter()
    solution = solved(problem)
    elapsed_seconds = time.perf_counter() - started_at

    assert len(problem.offers) == 500
    assert lateness_of(problem, solution) == (
        max(least_days.values()),
        sum(line.quantity.units for line, days in least_days.items() if days > 0),
    )
    assert plan_of(problem, solution).deadline_met is on_time_is_possible
    assert solution.proven_optimal is True
    assert elapsed_seconds < TIME_LIMIT.total_seconds()
