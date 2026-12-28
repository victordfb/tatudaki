from decimal import Decimal

from cava.core.shared_kernel.money import Money


def percent_cheaper(reference: Money, total: Money) -> Decimal | None:
    """How many percent of the reference the total is below it; None when it is not below, or the reference is 0."""
    if not reference.is_positive() or total >= reference:
        return None
    return (reference - total).amount * 100 / reference.amount


def is_cheaper_enough(reference: Money, total: Money, minimum_percent: Decimal) -> bool:
    """At least `minimum_percent` below the reference, compared exactly without dividing."""
    if not reference.is_positive():
        return False
    return (reference - total).amount * 100 >= reference.amount * minimum_percent
