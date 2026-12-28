import pytest

from cava.core.planning.domain.source_shipping import (
    ACTUALS_WINDOW,
    MINIMUM_ACTUALS,
    ShippingActual,
    SourceShippingEstimate,
    adjusted_estimate,
)
from cava.core.shared_kernel.money import Money

BASE = SourceShippingEstimate("Kabum", Money.of("45.00"), 2, 5)


def fees(*amounts: str) -> list[ShippingActual]:
    return [ShippingActual(Money.of(amount), None) for amount in amounts]


def days(*business_days: int) -> list[ShippingActual]:
    return [ShippingActual(None, count) for count in business_days]


def test_the_constants_are_the_window_of_five_and_the_minimum_of_three() -> None:
    assert (ACTUALS_WINDOW, MINIMUM_ACTUALS) == (5, 3)


def test_without_actuals_the_estimate_is_the_files() -> None:
    assert adjusted_estimate(BASE, []) == BASE


def test_fewer_than_three_fees_and_arrivals_change_nothing() -> None:
    actuals = [ShippingActual(Money.of("10.00"), 9), ShippingActual(Money.of("12.00"), 9)]

    assert adjusted_estimate(BASE, actuals) == BASE


def test_three_fees_replace_the_fee_with_their_median_and_keep_the_days() -> None:
    result = adjusted_estimate(BASE, fees("60.00", "20.00", "30.00"))

    assert result == SourceShippingEstimate("Kabum", Money.of("30.00"), 2, 5)


def test_the_median_of_an_even_count_is_the_half_up_average_of_the_middle_two() -> None:
    result = adjusted_estimate(BASE, fees("10.00", "20.00", "30.00", "41.01"))

    assert result.fee == Money.of("25.00")
    assert adjusted_estimate(BASE, fees("10.00", "20.01", "30.00", "41.00")).fee == Money.of("25.01")  # 25.005 up


def test_three_arrivals_replace_the_shipping_days_with_the_median_minus_the_handling_days() -> None:
    result = adjusted_estimate(BASE, days(8, 4, 6))

    assert result == SourceShippingEstimate("Kabum", Money.of("45.00"), 2, 4)  # median 6 - handling 2


def test_the_shipping_days_never_go_below_zero() -> None:
    assert adjusted_estimate(BASE, days(1, 1, 2)).shipping_business_days == 0


def test_the_median_of_an_even_count_of_arrivals_rounds_up() -> None:
    assert adjusted_estimate(BASE, days(4, 5, 7, 9)).shipping_business_days == 4  # (5 + 7) / 2 = 6, minus 2
    assert adjusted_estimate(BASE, days(4, 5, 8, 9)).shipping_business_days == 5  # 6.5 up to 7, minus 2


def test_only_the_newest_five_count_and_they_come_newest_first() -> None:
    actuals = fees("10.00", "10.00", "10.00", "10.00", "10.00", "99.00", "99.00", "99.00", "99.00")

    assert adjusted_estimate(BASE, actuals).fee == Money.of("10.00")


def test_a_fee_and_an_arrival_of_the_window_are_counted_apart() -> None:
    actuals = [
        ShippingActual(Money.of("20.00"), None),
        ShippingActual(Money.of("30.00"), 7),
        ShippingActual(None, 9),
        ShippingActual(Money.of("40.00"), 8),
    ]

    result = adjusted_estimate(BASE, actuals)

    assert result.fee == Money.of("30.00")  # three fees
    assert result.shipping_business_days == 6  # three arrivals: median 8 - handling 2


def test_the_window_is_taken_before_the_minimum_so_unknown_values_inside_it_count_against() -> None:
    actuals = [ShippingActual(None, None)] * 3 + fees("10.00", "10.00") + fees("10.00")

    assert adjusted_estimate(BASE, actuals) == BASE  # only two fees fall in the newest five


def test_the_handling_days_and_the_source_are_kept() -> None:
    result = adjusted_estimate(SourceShippingEstimate("Pichau", Money.of("10.00"), 3, 1), days(10, 10, 10))

    assert (result.source, result.handling_business_days, result.fee) == ("Pichau", 3, Money.of("10.00"))
    assert result.shipping_business_days == 7


@pytest.mark.parametrize("count", [1, 2])
def test_one_or_two_fees_never_replace_the_fee(count: int) -> None:
    assert adjusted_estimate(BASE, fees(*["1.00"] * count)).fee == BASE.fee
