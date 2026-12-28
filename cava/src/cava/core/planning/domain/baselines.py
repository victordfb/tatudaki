from collections import defaultdict
from collections.abc import Set
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from cava.core.planning.domain.plan_problem import PlanProblem
from cava.core.planning.domain.shopping_list import Line
from cava.core.planning.domain.values import OrderGroup, PaymentMethod
from cava.core.shared_kernel.money import Money

_ONE_DECIMAL_PLACE = Decimal("0.1")


@dataclass(frozen=True, slots=True)
class SingleStoreBaseline:
    """The lowest real total of buying everything the plan covers in one order of one order group (BR-BP-26)."""

    order_group: OrderGroup
    total: Money


@dataclass(frozen=True, slots=True)
class Saving:
    """What a plan saves against a simpler way of buying; negative when the plan costs more (BR-BP-26)."""

    amount: Money
    percent: Decimal  # of the baseline, half-up to one decimal place

    @classmethod
    def against(cls, baseline: Money, real_total: Money) -> Saving:
        amount = baseline - real_total
        if baseline.is_zero():
            return cls(amount, Decimal("0.0"))
        percent = (amount.amount * 100 / baseline.amount).quantize(_ONE_DECIMAL_PLACE, rounding=ROUND_HALF_UP)
        return cls(amount, percent + 0)  # + 0 turns -0.0 into 0.0


def cheapest_per_item_total(problem: PlanProblem, uncovered_lines: Set[int], most_days_late: int) -> Money:
    """What a buyer pays who picks each item by its unit price alone, among offers no later than the plan. Shipping is
    charged on the resulting orders; coupons and cashback are not counted (BR-BP-26)."""
    subtotals: defaultdict[tuple[OrderGroup, PaymentMethod], Money] = defaultdict(Money.zero)
    units_by_order: defaultdict[tuple[OrderGroup, PaymentMethod], int] = defaultdict(int)
    for line in problem.lines:
        if line.line_number not in uncovered_lines:
            for order, price, units in _cheapest_units(problem, line, most_days_late):
                subtotals[order] += price
                units_by_order[order] += units
    return Money.total(
        subtotal + problem.shipping_for(order_group, subtotal, units_by_order[order_group, method])
        for (order_group, method), subtotal in subtotals.items()
    )


def _cheapest_units(
    problem: PlanProblem, line: Line, most_days_late: int
) -> list[tuple[tuple[OrderGroup, PaymentMethod], Money, int]]:
    """The price of the line's units taken from each offer, the order they go to, and the units. Other lines are
    ignored."""
    priced_offers = [
        (*min((price, method) for method, price in offer.unit_prices.items()), offer)
        for offer in problem.candidate_offers_for(line)
        if problem.days_late(offer) <= most_days_late
    ]
    units_left = line.quantity.units
    bought = []
    for price, method, offer in sorted(priced_offers, key=lambda priced: (priced[0], priced[2].offer_id)):
        units = units_left if offer.available_units is None else min(units_left, offer.available_units)
        if units == 0:
            break
        bought.append(((offer.order_group, method), price * units, units))
        units_left -= units
    return bought
