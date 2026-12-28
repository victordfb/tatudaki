"""What the text of a shipping calculator's answer means, for every source: a fee, a delivery time, or no delivery.

The words are assumptions, like the layouts of the pages that carry them. Text that matches none of them is
`None`, never a guess: a fee is read only from an amount or from a free-shipping word.
"""

import re

from cava.core.collection.infrastructure.connectors.product_page_rules import BRL_AMOUNT
from cava.core.shared_kernel.money import Money, parse_brl
from cava.core.shared_kernel.result import Ok

_AMOUNT_ALONE = re.compile(rf"(?:frete:? ?)?(?P<amount>{BRL_AMOUNT})", re.IGNORECASE)
_FREE = re.compile(r"(?:frete )?gr[aá]tis[.!]?|frete gr[aá]tis[.!]?|sem custo[.!]?", re.IGNORECASE)
_BUSINESS_DAYS = re.compile(
    r"(?:(?P<low>[0-9]{1,3}) ?(?:a|-|e|até) ?)?(?P<high>[0-9]{1,3}) (?:dias? [úu]teis?|dia [úu]til)\b", re.IGNORECASE
)
_NOT_DELIVERED = re.compile(
    r"n[ãa]o (?:entregamos|realizamos entregas?|fazemos entregas?|h[áa] entrega|temos entrega)|"
    r"indispon[ií]vel para (?:este|o) cep|sem entrega para (?:este|o) cep",
    re.IGNORECASE,
)


def fee_of(text: str) -> Money | None:
    """ "R$ 39,90" is 39.90; "Grátis" is 0.00; "R$ 0,00" and any other text are not a fee."""
    normalized = " ".join(text.split())
    if _FREE.fullmatch(normalized):
        return Money.zero()
    amount = _AMOUNT_ALONE.fullmatch(normalized)
    if amount is None:
        return None
    price = parse_brl(amount["amount"])
    return price.value if isinstance(price, Ok) else None


def business_days_of(text: str) -> int | None:
    """The days a page states in business days; for a range the later one. Calendar days are not stated here."""
    days = _BUSINESS_DAYS.search(" ".join(text.split()))
    return None if days is None else int(days["high"])


def says_not_delivered(text: str) -> bool:
    return _NOT_DELIVERED.search(" ".join(text.split())) is not None
