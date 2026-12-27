"""One offer of the embedded data, which has the same fields on a sellers page and on a single-item page."""

import re
from dataclasses import dataclass
from datetime import datetime

from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, Seller
from cava.core.collection.domain.observation import ObservedListing
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.connectors.embedded_data import identifier_of, price_of, text_of, value_at
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_addresses import ItemId
from cava.core.collection.infrastructure.connectors.product_page_rules import BRL_AMOUNT, PagePrices, condition_of
from cava.core.shared_kernel.money import Money, parse_brl
from cava.core.shared_kernel.result import Err, Ok, Result

MERCADO_LIVRE_ID = SourceId("mercado-livre")

_ITEM_ID = re.compile(r"MLB[0-9]{1,20}")
_CURRENCY = "BRL"
_STOCK_CEILING = 1_000_000_000  # a larger number is damaged data
_CONDITIONS = {"new": Condition.NEW, "used": Condition.USED, "refurbished": Condition.REFURBISHED}

_GAP = r"[ ,;()|*\u2013\u2014-]*"
_PAID_BY_PIX = re.compile(
    rf"(?P<price>{BRL_AMOUNT}){_GAP}(?:[àa] vista\b{_GAP})?(?:(?:com )?[0-9]{{1,2}} ?% (?:off|de desconto)\b{_GAP})?"
    r"(?:no|via|com|pelo) pix\b(?! ?:)",  # with a colon it is the label of the next amount
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Offer:
    item_id: ItemId
    seller: Seller
    declared_condition: Condition
    prices: PagePrices
    stock: int | None  # 0: out of stock; None: available, with no quantity shown


@dataclass(frozen=True, slots=True)
class ClosedOffer:
    """The seller ended this offer for good."""

    item_id: ItemId


def item_id_of(data: object) -> ItemId | None:
    text = text_of(value_at(data, "item_id"))
    return None if text is None or _ITEM_ID.fullmatch(text) is None else ItemId(text)


def amounts_shown_as_pix(text_blocks: tuple[str, ...]) -> frozenset[Money]:
    """The amounts that the visible text calls "no Pix", in the same block or in the next one."""
    prices = (parse_brl(match["price"]) for match in _PAID_BY_PIX.finditer(" ".join(text_blocks)))
    return frozenset(price.value for price in prices if isinstance(price, Ok))


def read_offer(
    data: object, shown_as_pix: frozenset[Money], *, undeclared_status: str | None
) -> Result[Offer | ClosedOffer, str]:
    """An error names the field and never quotes the page. `undeclared_status` applies when the offer has none."""
    item_id = item_id_of(data)
    if item_id is None:
        return Err("item_id is missing or invalid")
    declared_status = value_at(data, "status")
    status = undeclared_status if declared_status is None else text_of(declared_status)
    if status == "closed":
        return Ok(ClosedOffer(item_id))
    if status not in ("active", "paused"):
        return Err("status is missing or unknown")
    seller = _seller(data)
    if isinstance(seller, Err):
        return seller
    quantity = _quantity(data)
    if isinstance(quantity, Err):
        return quantity
    stock = 0 if status == "paused" else quantity.value
    prices = _prices(data, shown_as_pix)
    if isinstance(prices, Err):
        return prices
    if stock != 0 and prices.value.card is None and prices.value.pix is None:
        return Err("price.amount is missing from an available offer")
    return Ok(Offer(item_id, seller.value, _declared_condition(data), prices.value, stock))


def listing_of(
    offer: Offer,
    *,
    title: str,
    url: str,
    seen_at: datetime,
    identifiers: ListingIdentifiers,
    per_customer_limit: int | None = None,
) -> Result[ObservedListing, str]:
    try:
        return Ok(
            ObservedListing(
                source_id=MERCADO_LIVRE_ID,
                external_id=offer.item_id,
                seller=offer.seller,
                url=url,
                title=title,
                # No page text: on a sellers page it may be about another offer.
                condition=condition_of(title, (), None, is_open_box=False, undeclared=offer.declared_condition),
                card_price=offer.prices.card,
                pix_price=offer.prices.pix,
                stock=offer.stock,
                seen_at=seen_at,
                per_customer_limit=per_customer_limit,
                identifiers=identifiers,
            )
        )
    except ValueError:  # its message can quote the page
        return Err("the offer data does not make a valid listing")


def _seller(data: object) -> Result[Seller, str]:
    """Only the public id, name and reputation: no other seller field is read (BR-COL-13)."""
    seller_id = identifier_of(value_at(data, "seller", "id"))
    if seller_id is None:
        return Err("seller.id is missing")
    name = text_of(value_at(data, "seller", "nickname"))
    if name is None:
        return Err("seller.nickname is missing")
    reputation = value_at(data, "seller", "reputation")
    shown = text_of(value_at(reputation, "power_seller_status")) or text_of(value_at(reputation, "level_id"))
    return Ok(Seller(seller_id, name, shown))


def _declared_condition(data: object) -> Condition:
    """A missing or unexpected value is never taken as new (BR-COL-12)."""
    return _CONDITIONS.get(text_of(value_at(data, "condition")) or "", Condition.UNKNOWN)


def _quantity(data: object) -> Result[int | None, str]:
    quantity = value_at(data, "available_quantity")
    if quantity is None:
        return Ok(None)
    if isinstance(quantity, bool) or not isinstance(quantity, int) or not 0 <= quantity < _STOCK_CEILING:
        return Err("available_quantity is not a valid quantity")
    return Ok(quantity)


def _prices(data: object, shown_as_pix: frozenset[Money]) -> Result[PagePrices, str]:
    card = price_of(value_at(data, "price", "amount"))
    pix = price_of(value_at(data, "price", "pix_amount"))
    has_price = card is not None or pix is not None
    currency = value_at(data, "price", "currency_id")
    if currency != _CURRENCY and (has_price or currency is not None):
        return Err("price.currency_id is not BRL")
    if card is not None and pix is not None and pix > card:
        return Err("price.pix_amount is above price.amount")
    if pix is None and card in shown_as_pix:
        return Err('the page shows price.amount as "no Pix" and price.pix_amount is missing')
    return Ok(PagePrices(card, pix))
