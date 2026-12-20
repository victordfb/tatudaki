from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from cava.core.planning.application.ports.plan_solver import NoFeasiblePlan
from cava.core.planning.domain.offer import Offer, OfferId, ShippingRule
from cava.core.planning.domain.plan_problem import Allocation, PlanProblem, PlanSolution
from cava.core.planning.domain.shopping_list import Line
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, ProductId, Quantity
from cava.core.planning.infrastructure.solver.highs_plan_solver import HighsPlanSolver
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok

TIME_LIMIT = timedelta(seconds=5)
KABUM = OrderGroup("Kabum")
PICHAU = OrderGroup("Pichau")
TERABYTE = OrderGroup("Terabyte")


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


def pay_now(problem: PlanProblem, solution: PlanSolution) -> Money:
    items = sum(
        (
            problem.offer(each.offer_id).unit_prices[each.payment_method].amount * each.units.units
            for each in solution.allocations
        ),
        Decimal(0),
    )
    used_groups = {problem.offer(each.offer_id).order_group for each in solution.allocations}
    shipping_fees = sum((problem.shipping_fee_for(group).amount for group in used_groups), Decimal(0))
    return Money(items + shipping_fees)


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
