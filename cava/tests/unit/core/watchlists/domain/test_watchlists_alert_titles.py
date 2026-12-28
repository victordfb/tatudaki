from decimal import Decimal

import pytest

from cava.core.shared_kernel.money import Money
from cava.core.watchlists.domain.alert_titles import (
    below_target_title,
    coupon_lowers_list_title,
    list_cheaper_title,
    ninety_day_low_title,
    rounded_percent,
)


@pytest.mark.parametrize(
    ("percent", "expected"),
    [
        ("3.5", "3.5"),
        ("3.45", "3.5"),  # half up
        ("3.449999", "3.4"),
        ("3.0", "3.0"),
        ("3", "3.0"),
        ("12.25", "12.3"),
    ],
)
def test_the_percent_rounds_half_up_to_one_decimal(percent: str, expected: str) -> None:
    assert rounded_percent(Decimal(percent)) == Decimal(expected)
    assert str(rounded_percent(Decimal(percent))) == expected


def test_the_list_cheaper_title_is_the_issue_text_with_a_decimal_comma() -> None:
    assert list_cheaper_title("3 PCs", Decimal("3.5")) == "3 PCs: lista 3,5% mais barata"


def test_the_list_cheaper_title_rounds_the_exact_percent() -> None:
    assert list_cheaper_title("3 PCs", Decimal("3.4999")) == "3 PCs: lista 3,5% mais barata"
    assert list_cheaper_title("3 PCs", Decimal(3)) == "3 PCs: lista 3,0% mais barata"


def test_the_below_target_title_shows_the_price_in_reais() -> None:
    assert below_target_title("RTX 5070", Money.of("3499.90")) == "RTX 5070: abaixo do preço-alvo (R$ 3.499,90)"


def test_the_ninety_day_low_title() -> None:
    title = ninety_day_low_title("RTX 5070", Money.of("3450.00"))

    assert title == "RTX 5070: menor preço dos últimos 90 dias (R$ 3.450,00)"


def test_the_coupon_title_quotes_the_list_name() -> None:
    assert coupon_lowers_list_title("PROMO10", "Kabum", "3 PCs") == 'Cupom PROMO10 (Kabum) baixou a lista "3 PCs"'
