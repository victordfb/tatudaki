import re
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import Enum

from cava.core.shared_kernel.result import Err, Ok, Result

CENTAVO = Decimal("0.01")


@dataclass(frozen=True, slots=True, order=True)
class Money:
    """Exact BRL amount, always with exactly two decimal places."""

    amount: Decimal

    def __post_init__(self) -> None:
        # Floats cannot represent centavos exactly, so only Decimal reaches the invariant (B8).
        if type(self.amount) is not Decimal:
            raise TypeError(f"Money needs a Decimal amount, got {type(self.amount).__name__}")
        if not self.amount.is_finite():
            raise ValueError(f"Money needs a finite amount, got {self.amount}")
        centavos = self.amount.quantize(CENTAVO)
        if self.amount != centavos:
            raise ValueError(
                f"{self.amount} has more than two decimal places; use Money.rounded_half_up to round explicitly"
            )
        object.__setattr__(self, "amount", centavos)

    @classmethod
    def of(cls, amount: Decimal | int | str) -> Money:
        if isinstance(amount, bool):
            raise TypeError("Money.of does not accept booleans")
        if isinstance(amount, float):
            raise TypeError("Money.of never accepts floats; pass a Decimal, an int or a decimal string")
        if isinstance(amount, int):
            return cls(Decimal(amount))
        if isinstance(amount, str):
            try:
                return cls(Decimal(amount))
            except InvalidOperation as invalid_decimal:
                raise ValueError(f'"{amount}" is not a decimal amount') from invalid_decimal
        return cls(amount)

    @classmethod
    def zero(cls) -> Money:
        return cls(Decimal("0.00"))

    @classmethod
    def rounded_half_up(cls, amount: Decimal) -> Money:
        """The only rounding entry point: half-up to the centavo, away from zero for negatives (BR-BP-16, B8)."""
        if type(amount) is not Decimal:
            raise TypeError(f"Money.rounded_half_up needs a Decimal, got {type(amount).__name__}")
        return cls(amount.quantize(CENTAVO, rounding=ROUND_HALF_UP))

    @staticmethod
    def total(amounts: Iterable[Money]) -> Money:
        running_total = Money.zero()
        for amount in amounts:
            running_total += amount
        return running_total

    def __add__(self, other: Money) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        return Money(self.amount + other.amount)

    def __sub__(self, other: Money) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        return Money(self.amount - other.amount)

    def __neg__(self) -> Money:
        return Money(-self.amount)

    def __mul__(self, quantity: int) -> Money:
        if isinstance(quantity, bool):
            raise TypeError("Money cannot be multiplied by a boolean")
        if not isinstance(quantity, int):
            return NotImplemented
        return Money(self.amount * quantity)

    __rmul__ = __mul__

    def scaled_by(self, factor: Decimal) -> Decimal:
        """Exact, unrounded product (e.g. a percentage discount); round it with Money.rounded_half_up."""
        return self.amount * factor

    def is_positive(self) -> bool:
        return self.amount > 0

    def is_zero(self) -> bool:
        return self.amount == 0

    def is_negative(self) -> bool:
        return self.amount < 0

    def __str__(self) -> str:
        return f"{self.amount} BRL"


class ParseErrorReason(Enum):
    UNRECOGNIZED_FORMAT = "unrecognized_format"
    NOT_POSITIVE = "not_positive"


@dataclass(frozen=True, slots=True)
class ParseError:
    text: str
    reason: ParseErrorReason

    @property
    def message(self) -> str:
        match self.reason:
            case ParseErrorReason.UNRECOGNIZED_FORMAT:
                return f'"{self.text}" is not a BRL price'
            case ParseErrorReason.NOT_POSITIVE:
                return f'"{self.text}" is not a positive BRL price'


_BRL_PRICE_PATTERN = re.compile(
    r"^(?P<leading_minus>-)?\s*(?:R\$)?\s*(?P<inner_minus>-)?\s*"
    r"(?P<integer>\d{1,3}(?:\.\d{3})+|\d+)(?:,(?P<cents>\d{2}))?$"
)


def parse_brl(text: str) -> Result[Money, ParseError]:
    """Parses a pt-BR price such as "R$ 4.299,90"; a price must be positive (BR-COL-1)."""
    normalized_text = text.replace("\u00a0", " ").replace("\u202f", " ").strip()
    price = _BRL_PRICE_PATTERN.fullmatch(normalized_text)
    if price is None:
        return Err(ParseError(text, ParseErrorReason.UNRECOGNIZED_FORMAT))
    amount = Decimal(price["integer"].replace(".", "") + "." + (price["cents"] or "00"))
    if price["leading_minus"] or price["inner_minus"] or amount == 0:
        return Err(ParseError(text, ParseErrorReason.NOT_POSITIVE))
    return Ok(Money(amount))


def format_brl(money: Money) -> str:
    """pt-BR display: Money("3177.00") -> "R$ 3.177,00"; Money("-150.00") -> "-R$ 150,00"."""
    us_digits = f"{abs(money.amount):,.2f}"
    pt_br_digits = us_digits.replace(",", "_").replace(".", ",").replace("_", ".")
    sign = "-" if money.is_negative() else ""
    return f"{sign}R$ {pt_br_digits}"
