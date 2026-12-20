from decimal import Decimal
from typing import Any

import pytest

from cava.core.shared_kernel.money import Money, ParseError, ParseErrorReason, parse_brl
from cava.core.shared_kernel.result import Err, Ok


@pytest.mark.parametrize(
    ("amount", "expected_text"),
    [(Decimal("4299"), "4299.00"), (Decimal("4299.9"), "4299.90"), (Decimal("4299.90"), "4299.90")],
)
def test_money_normalises_up_to_two_decimal_places_to_exactly_two(amount: Decimal, expected_text: str) -> None:
    money = Money(amount)

    assert money.amount == Decimal(expected_text)
    assert str(money.amount) == expected_text


def test_money_accepts_trailing_zeros_beyond_two_decimal_places() -> None:
    assert Money(Decimal("1.230")).amount == Decimal("1.23")


def test_money_rejects_more_than_two_significant_decimal_places() -> None:
    with pytest.raises(ValueError, match="more than two decimal places"):
        Money(Decimal("125.905"))


@pytest.mark.parametrize("amount", [Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")])
def test_money_rejects_non_finite_amounts(amount: Decimal) -> None:
    with pytest.raises(ValueError, match="finite"):
        Money(amount)


@pytest.mark.parametrize("amount", [4299.9, 4299, True])
def test_money_constructor_accepts_only_decimals(amount: Any) -> None:
    with pytest.raises(TypeError):
        Money(amount)


@pytest.mark.parametrize(
    ("amount", "expected"),
    [(10, Decimal("10.00")), ("4299.90", Decimal("4299.90")), (Decimal("0.5"), Decimal("0.50"))],
)
def test_of_accepts_ints_decimal_strings_and_decimals(amount: Decimal | int | str, expected: Decimal) -> None:
    assert Money.of(amount).amount == expected


def test_of_rejects_floats() -> None:
    with pytest.raises(TypeError, match="never accepts floats"):
        Money.of(4299.9)  # type: ignore[arg-type]


def test_of_rejects_booleans() -> None:
    with pytest.raises(TypeError):
        Money.of(True)


def test_of_rejects_text_that_is_not_a_decimal() -> None:
    with pytest.raises(ValueError, match="not a decimal amount"):
        Money.of("abc")


def test_of_applies_the_two_decimal_places_invariant() -> None:
    with pytest.raises(ValueError, match="more than two decimal places"):
        Money.of("0.001")


def test_equal_amounts_are_equal_and_hash_alike() -> None:
    assert Money.of("1.5") == Money.of("1.50")
    prices = {Money.of("1.5"): "promo"}
    assert prices[Money.of("1.50")] == "promo"


def test_money_is_ordered_by_amount() -> None:
    assert Money.of("9.99") < Money.of("10.00")
    assert max(Money.of(3), Money.of(-5), Money.of("3.01")) == Money.of("3.01")


def test_addition_subtraction_and_negation_are_exact() -> None:
    assert Money.of("0.10") + Money.of("0.20") == Money.of("0.30")
    assert Money.of("10.00") - Money.of("10.01") == Money.of("-0.01")
    assert -Money.of("4.50") == Money.of("-4.50")


def test_multiplication_by_a_quantity_works_on_both_sides() -> None:
    price = Money.of("4299.90")

    assert price * 3 == Money.of("12899.70")
    assert 3 * price == Money.of("12899.70")


def test_multiplication_by_a_boolean_is_rejected() -> None:
    with pytest.raises(TypeError):
        Money.of("1.00") * True


def test_multiplication_by_a_non_integer_is_not_supported() -> None:
    with pytest.raises(TypeError):
        Money.of("1.00") * Decimal("1.5")  # type: ignore[operator]


def test_addition_with_a_non_money_is_not_supported() -> None:
    with pytest.raises(TypeError):
        Money.of("1.00") + Decimal("1.00")  # type: ignore[operator]


def test_total_of_nothing_is_zero() -> None:
    assert Money.total([]) == Money.zero()
    assert Money.zero().amount == Decimal("0.00")


def test_total_sums_every_amount() -> None:
    assert Money.total([Money.of("4299.90"), Money.of("0.10"), Money.of("-100")]) == Money.of("4200.00")


def test_scaled_by_returns_the_exact_unrounded_product() -> None:
    assert Money.of("125.90").scaled_by(Decimal("0.05")) == Decimal("6.2950")


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        (Decimal("125.905"), Money.of("125.91")),
        (Decimal("125.904"), Money.of("125.90")),
        (Decimal("0.005"), Money.of("0.01")),
        (Decimal("-125.905"), Money.of("-125.91")),
    ],
)
def test_rounded_half_up_rounds_ties_away_from_zero(amount: Decimal, expected: Money) -> None:
    assert Money.rounded_half_up(amount) == expected


def test_rounded_half_up_accepts_only_decimals() -> None:
    with pytest.raises(TypeError):
        Money.rounded_half_up(125.905)  # type: ignore[arg-type]


def test_sign_predicates() -> None:
    assert Money.of("0.01").is_positive()
    assert not Money.zero().is_positive()
    assert Money.zero().is_zero()
    assert Money.of("-0.01").is_negative()
    assert not Money.zero().is_negative()


def test_str_is_a_diagnostic_amount_in_brl() -> None:
    assert str(Money.of("4299.9")) == "4299.90 BRL"


@pytest.mark.parametrize(
    ("text", "expected_amount"),
    [
        ("R$ 4.299,90", "4299.90"),
        ("R$4.299,90", "4299.90"),
        ("R$\u00a04.299,90", "4299.90"),
        ("R$\u202f4.299,90", "4299.90"),
        ("  R$ 4.299,90  ", "4299.90"),
        ("4.299,90", "4299.90"),
        ("R$ 4299,90", "4299.90"),
        ("R$ 4.299", "4299.00"),
        ("R$ 1.234.567,89", "1234567.89"),
        ("R$ 0,01", "0.01"),
    ],
)
def test_parse_brl_accepts_pt_br_prices(text: str, expected_amount: str) -> None:
    assert parse_brl(text) == Ok(Money.of(expected_amount))


@pytest.mark.parametrize(
    ("text", "expected_reason"),
    [
        ("grátis", ParseErrorReason.UNRECOGNIZED_FORMAT),
        ("", ParseErrorReason.UNRECOGNIZED_FORMAT),
        ("R$", ParseErrorReason.UNRECOGNIZED_FORMAT),
        ("R$ 4,5", ParseErrorReason.UNRECOGNIZED_FORMAT),
        ("R$ 4,999", ParseErrorReason.UNRECOGNIZED_FORMAT),
        ("R$ 4.29,90", ParseErrorReason.UNRECOGNIZED_FORMAT),
        ("4299.90", ParseErrorReason.UNRECOGNIZED_FORMAT),
        ("R$ 12.34", ParseErrorReason.UNRECOGNIZED_FORMAT),
        ("US$ 10,00", ParseErrorReason.UNRECOGNIZED_FORMAT),
        ("r$ 10,00", ParseErrorReason.UNRECOGNIZED_FORMAT),
        ("R$ 0,00", ParseErrorReason.NOT_POSITIVE),
        ("0", ParseErrorReason.NOT_POSITIVE),
        ("-10,00", ParseErrorReason.NOT_POSITIVE),
        ("R$ -10,00", ParseErrorReason.NOT_POSITIVE),
        ("-R$ 10,00", ParseErrorReason.NOT_POSITIVE),
    ],
)
def test_parse_brl_rejects_invalid_prices_with_a_reason(text: str, expected_reason: ParseErrorReason) -> None:
    assert parse_brl(text) == Err(ParseError(text, expected_reason))


def test_parse_error_keeps_the_original_text() -> None:
    original_text = "\u00a0R$\u00a00,00 "

    match parse_brl(original_text):
        case Err(error):
            assert error.text == original_text
        case Ok():
            raise AssertionError("expected an Err")


def test_parse_error_messages() -> None:
    assert ParseError("grátis", ParseErrorReason.UNRECOGNIZED_FORMAT).message == '"grátis" is not a BRL price'
    assert ParseError("-10,00", ParseErrorReason.NOT_POSITIVE).message == '"-10,00" is not a positive BRL price'
