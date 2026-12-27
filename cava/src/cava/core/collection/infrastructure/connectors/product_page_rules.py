"""What a product page means, for every source. Where a source keeps its data stays in that source's own parser."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from itertools import pairwise

from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers
from cava.core.collection.infrastructure.connectors.embedded_data import (
    first_offer_of,
    schema_term_of,
    text_of,
    value_at,
)
from cava.core.collection.infrastructure.connectors.html_document import HtmlDocument, HtmlElement
from cava.core.shared_kernel.money import Money, parse_brl
from cava.core.shared_kernel.result import Err, Ok, Result

_NOT_THE_PRODUCT_TAGS = frozenset({"header", "footer", "nav"})
_STRUCK_OUT_TAGS = frozenset({"del", "s", "strike"})

_BELOW_THE_CEILING = r"(?:[0-9]{1,3}(?:\.[0-9]{3}){1,2}|[0-9]{1,9})"  # reais, up to 999.999.999
BRL_AMOUNT = rf"R\$ ?{_BELOW_THE_CEILING}(?:,[0-9]{{2}})?(?![0-9]|[.,][0-9])"
_SINGLE_PAYMENT = re.compile(rf"(?<![0-9.,])1 ?x (?:de )?(?P<price>{BRL_AMOUNT})", re.IGNORECASE)
_LIMIT_PER_CUSTOMER = re.compile(
    r"\blimite de (?P<limit>[0-9]{1,6}) ?(?:unidades?|unidade\(s\))? ?por (?:cpf|cliente)\b", re.IGNORECASE
)

_REFURBISHED = r"(?:recondicionad[oa]s?|refurbished)\b"
_USED = r"(?:open[ -]?box|usad[oa]s?|seminov[oa]s?)\b"
_CONDITION_MARKS = ((_REFURBISHED, Condition.REFURBISHED), (_USED, Condition.USED))
_MARK_PREFIX = r"(?:(?:produto|item|condição) ?:? ?)?"
_LONGEST_MARK = 60  # characters; a longer block is a description, where "usado" can mean anything

_DECLARED_CONDITIONS = {
    "newcondition": Condition.NEW,
    "usedcondition": Condition.USED,
    "damagedcondition": Condition.USED,
    "refurbishedcondition": Condition.REFURBISHED,
}
_OUT_OF_STOCK_AVAILABILITIES = frozenset({"outofstock", "soldout", "discontinued"})

_SOLD_BY = r"\bvendido(?: e \w+)? por\b"
_ENDS_WITH_SOLD_BY = re.compile(rf".*{_SOLD_BY} ?:?", re.IGNORECASE)

_CODE_LABEL_ALONE = re.compile(r"(?:EAN|GTIN|Part Number|MPN|Modelo) ?:?", re.IGNORECASE)
_GTIN_LABEL = re.compile(r"\W*(?:EAN|GTIN) ?: ?(?P<code>[0-9]{8,14})\b", re.IGNORECASE)
_MPN_LABEL = re.compile(r"\W*(?:Part Number|MPN) ?: ?(?P<code>\S{1,60})(?!\S)", re.IGNORECASE)
_MODEL_LABEL = re.compile(r"\W*Modelo ?: ?(?P<code>\S.{0,99})$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ShownPrice:
    """A price of the embedded data, with the name of its field for the failure messages."""

    field: str
    amount: Money | None


@dataclass(frozen=True, slots=True)
class PagePrices:
    card: Money | None
    pix: Money | None


def text_of_the_product(document: HtmlDocument, leads_to_another_product: Callable[[str], bool]) -> tuple[str, ...]:
    """The text blocks about the product itself; the test receives the `href` of each link."""

    def is_about_something_else(element: HtmlElement) -> bool:
        if element.tag in _NOT_THE_PRODUCT_TAGS or element.tag in _STRUCK_OUT_TAGS:
            return True
        return element.tag == "a" and leads_to_another_product(element.attributes.get("href", ""))

    return document.main.text_blocks(excluding=is_about_something_else)


def prices_of(
    regular: ShownPrice, pix: ShownPrice, own_text: tuple[str, ...], member_programme: re.Pattern[str]
) -> Result[PagePrices, str]:
    """Card is the 1x price, otherwise the regular one (BR-COL-17); prices that contradict each other are an error."""
    if regular.amount is not None and pix.amount is not None and pix.amount > regular.amount:
        return Err(f"{pix.field} is above {regular.field}")
    single_payments = _single_payment_prices(own_text, member_programme)
    if len(single_payments) > 1:
        return Err("the page shows different 1x prices")
    if not single_payments:
        return Ok(PagePrices(regular.amount, pix.amount))
    single_payment = single_payments.pop()
    if regular.amount is not None and single_payment > regular.amount:
        return Err(f"the 1x price is above {regular.field}")
    if pix.amount is not None and single_payment < pix.amount:  # such as the price of a warranty
        return Err(f"the 1x price is below {pix.field}")
    return Ok(PagePrices(single_payment, pix.amount))


def _single_payment_prices(own_text: tuple[str, ...], member_programme: re.Pattern[str]) -> set[Money]:
    parsed_prices = (
        parse_brl(match["price"])
        for block in own_text
        if member_programme.search(block) is None
        for match in _SINGLE_PAYMENT.finditer(block)
    )
    return {price.value for price in parsed_prices if isinstance(price, Ok)}


def limit_per_customer(own_text: tuple[str, ...]) -> int | None:
    limits = (int(match["limit"]) for block in own_text for match in _LIMIT_PER_CUSTOMER.finditer(block))
    return min(limits, default=None)


def condition_of(
    title: str, own_text: tuple[str, ...], structured: object, *, is_open_box: bool, undeclared: Condition
) -> Condition:
    """Marks win over the condition declared in the JSON-LD; `undeclared` applies when there is neither."""
    short_blocks = [block for block in own_text if len(block) <= _LONGEST_MARK]
    for mark, condition in _CONDITION_MARKS:
        in_title = re.search(rf"\b{mark}", title, re.IGNORECASE)
        if in_title or any(re.match(_MARK_PREFIX + mark, block, re.IGNORECASE) for block in short_blocks):
            return condition
    if is_open_box:
        return Condition.USED
    declared = schema_term_of(value_at(first_offer_of(structured), "itemCondition"))
    return undeclared if declared is None else _DECLARED_CONDITIONS.get(declared, Condition.UNKNOWN)


def is_declared_out_of_stock(structured: object) -> bool:
    return schema_term_of(value_at(first_offer_of(structured), "availability")) in _OUT_OF_STOCK_AVAILABILITIES


def require_sold_by(
    store_name: str, structured: object, own_text: tuple[str, ...], *, spelling: str
) -> Result[None, str]:
    """For a store that is always its own seller: a price from another seller must not be stored as the store's.

    `spelling` is the regular expression of the store's name, and `store_name` is the name in the messages.
    """
    seller = value_at(first_offer_of(structured), "seller")
    declared = value_at(seller, "name") if isinstance(seller, dict) else seller
    # A name that cannot be read is not the store's either.
    if declared is not None and re.match(rf"{spelling}\b", text_of(declared) or "", re.IGNORECASE) is None:
        return Err(f"offers.seller in the JSON-LD is not {store_name}")
    sold_by_another = re.compile(rf"{_SOLD_BY}(?! ?:? ?{spelling}\b)", re.IGNORECASE)
    if any(sold_by_another.search(block) for block in with_labels_joined(own_text, _ENDS_WITH_SOLD_BY)):
        return Err(f'the "Vendido por" text does not name {store_name}')
    return Ok(None)


def structured_identifiers(structured: object) -> ListingIdentifiers:
    brand = value_at(structured, "brand")
    return ListingIdentifiers(
        gtin=text_of(value_at(structured, "gtin13")) or text_of(value_at(structured, "gtin")),
        brand=text_of(brand) or text_of(value_at(brand, "name")),
        mpn=text_of(value_at(structured, "mpn")),
    )


def labelled_identifiers(own_text: tuple[str, ...]) -> ListingIdentifiers:
    blocks = with_labels_joined(own_text, _CODE_LABEL_ALONE)
    return ListingIdentifiers(
        gtin=_labelled(_GTIN_LABEL, blocks), model=_labelled(_MODEL_LABEL, blocks), mpn=_labelled(_MPN_LABEL, blocks)
    )


def with_labels_joined(own_text: tuple[str, ...], label_alone: re.Pattern[str]) -> tuple[str, ...]:
    """Every block, with a label that stands alone joined to the block after it, as in a table."""
    return tuple(
        f"{block.rstrip(' :')}: {following}" if label_alone.fullmatch(block) else block
        for block, following in pairwise((*own_text, ""))
    )


def _labelled(label: re.Pattern[str], blocks: tuple[str, ...]) -> str | None:
    return next((text_of(match["code"]) for block in blocks if (match := label.match(block))), None)
