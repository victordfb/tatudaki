import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from cava.core.shared_kernel.clock import in_business_time_zone
from cava.core.shared_kernel.money import Money, format_brl, parse_brl
from cava.core.shared_kernel.result import Err, Ok, Result

INVALID_AMOUNT = "Valor inválido. Use o formato R$ 1.234,56."
INVALID_DEADLINE = "Prazo inválido. Use dd/mm/aaaa."
INVALID_PERCENT = "Percentual inválido: informe um valor entre 0 e 100 (por exemplo 10 ou 3,5), com até 2 casas."
INVALID_DATE = "Data inválida. Use dd/mm/aaaa."

_DEADLINE = re.compile(r"(?P<day>\d{2})/(?P<month>\d{2})/(?P<year>\d{4})")
_PERCENT = re.compile(r"\d{1,3}(?:,\d{1,2})?")


def format_money(money: Money) -> str:
    return format_brl(money)


def format_signed_money(money: Money) -> str:
    """A deviation: "+R$ 33,30", "-R$ 150,00", and "R$ 0,00" for zero."""
    return f"+{format_brl(money)}" if money.is_positive() else format_brl(money)


def format_date(day: date) -> str:
    return day.strftime("%d/%m/%Y")


def format_instant(instant: datetime) -> str:
    return in_business_time_zone(instant).strftime("%d/%m/%Y %H:%M")


def format_percent(value: Decimal, places: int = 1) -> str:
    return f"{_rounded(value, places)}%".replace(".", ",")


def format_signed_percent(value: Decimal, places: int = 1) -> str:
    rounded = _rounded(value, places)
    sign = "+" if rounded > 0 else ""
    return f"{sign}{rounded}%".replace(".", ",")


def parse_amount(text: str) -> Result[Money, str]:
    """A positive pt-BR price such as "4.230,00" or "R$ 4.230,00"; the rules are `parse_brl`'s."""
    match parse_brl(text):
        case Ok(money):
            return Ok(money)
        case Err():
            return Err(INVALID_AMOUNT)


def parse_optional_amount(text: str) -> Result[Money | None, str]:
    if not text.strip():
        return Ok(None)
    return parse_amount(text)


def parse_deadline(text: str) -> Result[date | None, str]:
    """`dd/mm/aaaa`, or nothing for no deadline."""
    stripped = text.strip()
    if not stripped:
        return Ok(None)
    matched = _DEADLINE.fullmatch(stripped)
    if matched is None:
        return Err(INVALID_DEADLINE)
    try:
        return Ok(date(int(matched["year"]), int(matched["month"]), int(matched["day"])))
    except ValueError:
        return Err(INVALID_DEADLINE)


def format_rate(value: Decimal) -> str:
    """A rate without trailing zeros: "10%" and "3,5%"."""
    return f"{format(value.normalize(), 'f')}%".replace(".", ",")


def parse_percent(text: str) -> Result[Decimal, str]:
    """A pt-BR percent such as "10" or "3,5", above 0 and at most 100, with at most 2 decimals."""
    stripped = text.strip().removesuffix("%").strip()
    if _PERCENT.fullmatch(stripped) is None:
        return Err(INVALID_PERCENT)
    try:
        value = Decimal(stripped.replace(",", "."))
    except InvalidOperation:
        return Err(INVALID_PERCENT)
    if value <= 0 or value > 100:
        return Err(INVALID_PERCENT)
    return Ok(value)


def _rounded(value: Decimal, places: int) -> Decimal:
    rounded = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    return abs(rounded) if rounded.is_zero() else rounded
