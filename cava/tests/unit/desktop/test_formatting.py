from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from cava.desktop.formatting import (
    INVALID_AMOUNT,
    INVALID_DEADLINE,
    format_date,
    format_instant,
    format_money,
    format_percent,
    format_signed_money,
    format_signed_percent,
    parse_amount,
    parse_deadline,
    parse_optional_amount,
)


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        ("1234.56", "R$ 1.234,56"),
        ("-150.00", "-R$ 150,00"),
        ("0", "R$ 0,00"),
        ("1234567.89", "R$ 1.234.567,89"),
    ],
)
def test_money_is_pt_br(amount: str, expected: str) -> None:
    assert format_money(Money.of(amount)) == expected


@pytest.mark.parametrize(
    ("amount", "expected"),
    [("33.30", "+R$ 33,30"), ("-150.00", "-R$ 150,00"), ("0", "R$ 0,00")],
)
def test_signed_money_marks_only_a_positive_amount(amount: str, expected: str) -> None:
    assert format_signed_money(Money.of(amount)) == expected


def test_date_is_day_month_year_with_zero_padding() -> None:
    assert format_date(date(2027, 1, 5)) == "05/01/2027"


def test_instant_is_converted_to_sao_paulo() -> None:
    assert format_instant(datetime(2026, 12, 20, 17, 0, tzinfo=UTC)) == "20/12/2026 14:00"


def test_naive_instant_is_refused() -> None:
    with pytest.raises(ValueError, match="naive"):
        format_instant(datetime(2026, 12, 20, 17, 0))


@pytest.mark.parametrize(
    ("value", "expected"),
    [("9.8", "9,8%"), ("-0.5", "-0,5%"), ("0", "0,0%"), ("12", "12,0%")],
)
def test_percent_uses_a_decimal_comma(value: str, expected: str) -> None:
    assert format_percent(Decimal(value)) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [("1.5", "+1,5%"), ("-0.5", "-0,5%"), ("0", "0,0%")],
)
def test_signed_percent_marks_only_a_positive_value(value: str, expected: str) -> None:
    assert format_signed_percent(Decimal(value)) == expected


def test_percent_rounds_half_up_and_never_shows_a_negative_zero() -> None:
    assert format_percent(Decimal("0.79")) == "0,8%"
    assert format_percent(Decimal("0.25")) == "0,3%"
    assert format_percent(Decimal("-0.04")) == "0,0%"
    assert format_signed_percent(Decimal("-0.04")) == "0,0%"
    assert format_signed_percent(Decimal("0.04")) == "0,0%"


def test_percent_with_two_places() -> None:
    assert format_percent(Decimal("2"), 2) == "2,00%"


@pytest.mark.parametrize("text", ["4.230,00", "R$ 4.230,00", "4230,00", "4230", " 4230 "])
def test_amount_accepts_pt_br_prices(text: str) -> None:
    assert parse_amount(text) == Ok(Money.of("4230.00"))


@pytest.mark.parametrize("text", ["0", "-5", "abc", "4230.50", "4,5", ""])
def test_amount_refuses_everything_else_with_one_message(text: str) -> None:
    assert parse_amount(text) == Err(INVALID_AMOUNT)
    assert INVALID_AMOUNT == "Valor inválido. Use o formato R$ 1.234,56."


def test_optional_amount_blank_is_none() -> None:
    assert parse_optional_amount("") == Ok(None)
    assert parse_optional_amount("   ") == Ok(None)


def test_optional_amount_uses_the_same_parser() -> None:
    assert parse_optional_amount("30,00") == Ok(Money.of("30.00"))
    assert parse_optional_amount("x") == Err(INVALID_AMOUNT)


def test_deadline_parses_day_month_year() -> None:
    assert parse_deadline("15/01/2027") == Ok(date(2027, 1, 15))
    assert parse_deadline("  15/01/2027 ") == Ok(date(2027, 1, 15))


def test_empty_deadline_is_no_deadline() -> None:
    assert parse_deadline("") == Ok(None)
    assert parse_deadline("   ") == Ok(None)


@pytest.mark.parametrize("text", ["31/02/2027", "2027-01-15", "15/01/27", "1/1/2027", "15/13/2027", "abc"])
def test_deadline_refuses_invalid_dates(text: str) -> None:
    assert parse_deadline(text) == Err(INVALID_DEADLINE)
    assert INVALID_DEADLINE == "Prazo inválido. Use dd/mm/aaaa."
