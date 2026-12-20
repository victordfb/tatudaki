import pytest

from cava.core.shared_kernel.money import Money, format_brl, parse_brl
from cava.core.shared_kernel.result import Ok


@pytest.mark.parametrize(
    ("amount", "expected_text"),
    [
        ("3177.00", "R$ 3.177,00"),
        ("0", "R$ 0,00"),
        ("1234567.89", "R$ 1.234.567,89"),
        ("0.5", "R$ 0,50"),
        ("999.99", "R$ 999,99"),
        ("-150", "-R$ 150,00"),
    ],
)
def test_format_brl_writes_pt_br_prices(amount: str, expected_text: str) -> None:
    assert format_brl(Money.of(amount)) == expected_text


@pytest.mark.parametrize("amount", ["0.01", "4299.90", "1234567.89", "1000"])
def test_formatted_positive_prices_parse_back_to_the_same_money(amount: str) -> None:
    money = Money.of(amount)

    assert parse_brl(format_brl(money)) == Ok(money)
