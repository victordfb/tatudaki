"""Prices from visible text: an amount counts only when the text right after it says how it is paid."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import pairwise

from cava.core.collection.infrastructure.connectors.product_page_rules import BRL_AMOUNT
from cava.core.shared_kernel.money import Money, parse_brl
from cava.core.shared_kernel.result import Err, Ok, Result

_AMOUNT = re.compile(BRL_AMOUNT)
_CURRENCY = "R$"

_GAP = r"[ ,;()|*\u2013\u2014-]*"  # no full stop: a new sentence is about something else
_IN_FULL = rf"[àa] vista\b{_GAP}"
_DISCOUNT = rf"com [0-9]{{1,2}}(?:,[0-9]{{1,2}})? ?% de desconto\b{_GAP}"
_BY = r"(?:no|via|com|pelo)"

_PAID_BY_PIX = re.compile(
    rf"{_GAP}(?:{_IN_FULL})?(?:{_DISCOUNT})?{_BY} (?:boleto(?: ou | e | ?/ ?))?pix\b", re.IGNORECASE
)
_PAID_BY_CARD = re.compile(rf"{_GAP}(?:{_IN_FULL})?(?:em 1 ?x\b{_GAP})?(?:no|com) cartão\b", re.IGNORECASE)
_PAID_BY_BOLETO = re.compile(rf"{_GAP}{_IN_FULL}(?:{_DISCOUNT})?{_BY} boleto\b", re.IGNORECASE)
_PAID_IN_FULL = re.compile(rf"{_GAP}[àa] vista\b", re.IGNORECASE)

# "No PIX à vista: R$ 10,00" is about the amount after it. A full stop ends the label.
_REST_OF_A_LABEL = re.compile(r"[^.:]*:")

_INSTALMENT_OR_SAVING = re.compile(
    r"(?:[0-9] ?x(?: de)?|\bparcelas de|\b(?:economize|economia de|desconto de)(?: até)?)[ :]*$", re.IGNORECASE
)
_INSTALMENT_COUNT = r"(?:(?<![0-9])0*(?:[2-9]|[1-9][0-9]+) ?x\b|\b(?:vezes|parcelas?)\b)"  # "1x" is a single payment
_INSTALMENT_OF = re.compile(rf"{_INSTALMENT_COUNT}[^0-9.]{{0,40}}\bde[ :]*$", re.IGNORECASE)
# Without "de" the count may close the text of the amount before it, so it excludes only a card price.
_AFTER_INSTALMENT_COUNT = re.compile(
    rf"{_INSTALMENT_COUNT}(?: (?:sem|com) juros)?(?: no cartão(?: de crédito)?)?[ :]*$", re.IGNORECASE
)
_LONGEST_TEXT_BEFORE = 60  # characters; more than any text that the patterns above accept
_WITH_INTEREST = re.compile(r"\bcom juros\b", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class TextPrices:
    regular_card: Money | None
    pix: Money | None


@dataclass(frozen=True, slots=True)
class _ShownAmount:
    price: Money
    before: str
    block_names_members: bool
    after_in_block: str
    after_in_next_block: str

    @property
    def after(self) -> str:
        return f"{self.after_in_block} {self.after_in_next_block}"

    def is_paid_as(self, payment: re.Match[str], member_programme: re.Pattern[str]) -> bool:
        """Whether `payment`, a match in `after`, is about this amount and open to everyone."""
        return not self._is_label_of_the_next_amount(payment) and not self._is_for_members(payment, member_programme)

    def _is_label_of_the_next_amount(self, payment: re.Match[str]) -> bool:
        block_of_the_payment = self.after if self._reaches_the_next_block(payment) else self.after_in_block
        return _REST_OF_A_LABEL.match(block_of_the_payment, payment.end()) is not None

    def _is_for_members(self, payment: re.Match[str], member_programme: re.Pattern[str]) -> bool:
        """The next block counts only when it says how this amount is paid."""
        if self.block_names_members:
            return True
        return self._reaches_the_next_block(payment) and member_programme.search(self.after_in_next_block) is not None

    def _reaches_the_next_block(self, payment: re.Match[str]) -> bool:
        return payment.end() > len(self.after_in_block)


def prices_in_text(own_text: tuple[str, ...], member_programme: re.Pattern[str]) -> Result[TextPrices, str]:
    """The regular card price and the PIX price; two different values of one of them are an error.

    The "1x de R$ ..." line is not read here: it belongs to the rules that every source shares.
    """
    card_prices: set[Money] = set()
    pix_prices: set[Money] = set()
    for amount in _amounts_in(own_text, member_programme):
        if _is_instalment_or_saving(amount):
            continue
        if payment := _PAID_BY_PIX.match(amount.after):
            if amount.is_paid_as(payment, member_programme):
                pix_prices.add(amount.price)
        elif payment := _PAID_BY_CARD.match(amount.after):
            follows_a_count = _AFTER_INSTALMENT_COUNT.search(amount.before) is not None
            if not follows_a_count and amount.is_paid_as(payment, member_programme):
                card_prices.add(amount.price)
        elif _PAID_BY_BOLETO.match(amount.after):
            continue
        elif (payment := _PAID_IN_FULL.match(amount.after)) and amount.is_paid_as(payment, member_programme):
            return Err('an "à vista" price does not say how it is paid')
    if len(card_prices) > 1:
        return Err("the page shows different card prices")
    if len(pix_prices) > 1:
        return Err("the page shows different PIX prices")
    return Ok(TextPrices(next(iter(card_prices), None), next(iter(pix_prices), None)))


def _is_instalment_or_saving(amount: _ShownAmount) -> bool:
    return (
        _INSTALMENT_OR_SAVING.search(amount.before) is not None
        or _INSTALMENT_OF.search(amount.before) is not None
        or _WITH_INTEREST.search(amount.after) is not None
    )


def _amounts_in(own_text: tuple[str, ...], member_programme: re.Pattern[str]) -> Iterator[_ShownAmount]:
    before = ""
    for block, next_block in pairwise((*own_text, "")):
        block_names_members = member_programme.search(block) is not None
        end_of_previous = 0
        for match in _AMOUNT.finditer(block):
            next_amount = block.find(_CURRENCY, match.end())
            is_last_in_block = next_amount == -1
            price = parse_brl(match[0])
            if isinstance(price, Ok):  # zero is not a price
                yield _ShownAmount(
                    price=price.value,
                    before=f"{before} {block[end_of_previous : match.start()]}",
                    block_names_members=block_names_members,
                    after_in_block=block[match.end() :] if is_last_in_block else block[match.end() : next_amount],
                    after_in_next_block=next_block.partition(_CURRENCY)[0] if is_last_in_block else "",
                )
            before = ""
            end_of_previous = match.end()
        before = f"{before} {block[end_of_previous:]}"[-_LONGEST_TEXT_BEFORE:]
