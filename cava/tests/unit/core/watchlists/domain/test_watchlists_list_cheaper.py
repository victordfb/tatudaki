from decimal import Decimal

import pytest

from cava.core.shared_kernel.money import Money
from cava.core.watchlists.domain.list_cheaper import is_cheaper_enough, percent_cheaper

THREE = Decimal(3)


def test_the_issue_scenario_is_three_and_a_half_percent() -> None:
    assert percent_cheaper(Money.of("10000.00"), Money.of("9650.00")) == Decimal("3.5")


@pytest.mark.parametrize("total", ["10000.00", "10000.01", "12000.00"])
def test_a_total_that_is_not_below_the_reference_has_no_percent(total: str) -> None:
    assert percent_cheaper(Money.of("10000.00"), Money.of(total)) is None


@pytest.mark.parametrize("reference", ["0.00", "-5.00"])
def test_a_reference_that_is_not_positive_has_no_percent(reference: str) -> None:
    assert percent_cheaper(Money.of(reference), Money.of("-10.00")) is None


@pytest.mark.parametrize(
    ("total", "expected"),
    [
        ("9650.00", True),
        ("9700.00", True),  # exactly 3.00%
        ("9700.01", False),  # 2.9999%
        ("9800.00", False),
        ("10000.00", False),
        ("10100.00", False),
        ("0.00", True),
    ],
)
def test_at_least_three_percent_is_inclusive_and_exact(total: str, expected: bool) -> None:
    assert is_cheaper_enough(Money.of("10000.00"), Money.of(total), THREE) is expected


def test_the_boundary_is_exact_where_a_division_would_round() -> None:
    reference = Money.of("3.00")  # 3% of 3.00 is 0.09, which a binary float cannot hold
    assert is_cheaper_enough(reference, Money.of("2.91"), THREE) is True
    assert is_cheaper_enough(reference, Money.of("2.92"), THREE) is False


@pytest.mark.parametrize("reference", ["0.00", "-1.00"])
def test_a_reference_that_is_not_positive_is_never_cheaper_enough(reference: str) -> None:
    assert is_cheaper_enough(Money.of(reference), Money.of("-100.00"), THREE) is False


def test_the_minimum_percent_is_a_parameter() -> None:
    assert is_cheaper_enough(Money.of("100.00"), Money.of("95.00"), Decimal(5)) is True
    assert is_cheaper_enough(Money.of("100.00"), Money.of("95.01"), Decimal(5)) is False
