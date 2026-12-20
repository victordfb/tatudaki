from datetime import datetime, timedelta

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


def test_a_per_customer_limit_splits_the_line_between_sources() -> None:
    problem = built(
        [a_line(1, "RTX 4060", 3, "rtx-4060")],
        [
            an_offer("kabum-rtx", "rtx-4060", KABUM, card("1049.00"), per_customer_limit=2),
            an_offer("pichau-rtx", "rtx-4060", PICHAU, card("1079.00"), stock=10),
        ],
        shipping((KABUM, "0.00"), (PICHAU, "0.00")),
    )

    assert solved(problem).allocations == (allocation(1, "kabum-rtx", 2), allocation(1, "pichau-rtx", 1))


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

    assert solved(problem).allocations == (allocation(1, "kabum-ssd", 1), allocation(2, "kabum-cabo", 1))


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

    assert solved(problem).allocations == (allocation(1, "kabum-ssd", 1), allocation(2, "kabum-cabo", 1))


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
