from decimal import Decimal

from pytest_bdd import parsers, scenarios, then, when

from cava.core.shared_kernel.money import Money, ParseError, parse_brl
from cava.core.shared_kernel.result import Err, Ok, Result

scenarios("money.feature")


@when(parsers.parse('"{text}" is parsed'), target_fixture="result")
def parse_price(text: str) -> Result[Money, ParseError]:
    return parse_brl(text)


@then("the result is Ok(4299.90 BRL)")
def result_is_the_parsed_price(result: Result[Money, ParseError]) -> None:
    assert result == Ok(Money(Decimal("4299.90")))


@then("the result is Err(ParseError)")
def result_is_a_parse_error(result: Result[Money, ParseError]) -> None:
    match result:
        case Err(error):
            assert isinstance(error, ParseError)
        case Ok():
            raise AssertionError("expected an Err")


@then("125.905 rounds to 125.91 and 125.904 to 125.90")
def half_up_rounding() -> None:
    assert Money.rounded_half_up(Decimal("125.905")) == Money(Decimal("125.91"))
    assert Money.rounded_half_up(Decimal("125.904")) == Money(Decimal("125.90"))
