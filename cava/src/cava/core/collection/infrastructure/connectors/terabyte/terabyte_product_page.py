import dataclasses
import re
from http import HTTPStatus

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.embedded_data import (
    first_offer_of,
    schema_term_of,
    structured_product_of,
    text_of,
    value_at,
)
from cava.core.collection.infrastructure.connectors.html_document import HtmlDocument
from cava.core.collection.infrastructure.connectors.numbered_product_address import (
    ProductAddress,
    is_another_product,
    product_address_of,
)
from cava.core.collection.infrastructure.connectors.product_page_rules import (
    PagePrices,
    ShownPrice,
    condition_of,
    is_declared_out_of_stock,
    labelled_identifiers,
    limit_per_customer,
    prices_of,
    require_sold_by,
    structured_identifiers,
    text_of_the_product,
)
from cava.core.collection.infrastructure.connectors.terabyte.terabyte_price_text import prices_in_text
from cava.core.shared_kernel.result import Err, Ok, Result

TERABYTE_ID = SourceId("terabyte")

_TERABYTE_SELLER = Seller(TERABYTE_ID.value, "Terabyte")
_TERABYTE_SPELLING = r"terabyte(?: ?shop)?"
_GONE_STATUSES = frozenset({HTTPStatus.NOT_FOUND, HTTPStatus.GONE})
_IN_STOCK_AVAILABILITIES = frozenset({"instock", "limitedavailability"})

_NOT_FOUND = re.compile(r"\W*(?:ops\W+)?produto não encontrado\b", re.IGNORECASE)
_SOLD_OUT = re.compile(r"(?:produto )?(?:esgotado|indisponível)[.!]?", re.IGNORECASE)
_MEMBER_PROGRAMME = re.compile(r"\b(?:clube|assinantes?|membros?|vip)\b", re.IGNORECASE)


def parse_product_page(page: LoadedPage) -> Result[ObservedListing | ListingGone, ConnectorFailure]:
    """Reads the JSON-LD and the visible prices. Missing or contradictory data is a failure, never a guess."""
    return _read_page(page).map_err(
        lambda problem: ConnectorFailure(FailureKind.UNREADABLE, f"{page.requested_url}: {problem}")
    )


def _read_page(page: LoadedPage) -> Result[ObservedListing | ListingGone, str]:
    if page.status in _GONE_STATUSES:
        return Ok(ListingGone())
    requested, address = product_address_of(page.requested_url), product_address_of(page.final_url)
    if requested is None or address is None:
        return Err("the address did not lead to a product page")
    if (requested.host, requested.external_id) != (address.host, address.external_id):
        return Err("the address led to another product")
    document = HtmlDocument.parse(page.html)
    own_text = text_of_the_product(document, lambda href: is_another_product(href, address))
    structured = structured_product_of(document)
    if structured is None:
        if any(_NOT_FOUND.match(block) for block in own_text):
            return Ok(ListingGone())
        return Err("the JSON-LD Product is missing")
    return _read_product(structured, own_text, address, page)


def _read_product(
    structured: object, own_text: tuple[str, ...], address: ProductAddress, page: LoadedPage
) -> Result[ObservedListing, str]:
    title = text_of(value_at(structured, "name"))
    if title is None:
        return Err("name is missing from the JSON-LD")
    sold_by_terabyte = require_sold_by("Terabyte", structured, own_text, spelling=_TERABYTE_SPELLING)
    if isinstance(sold_by_terabyte, Err):
        return sold_by_terabyte
    out_of_stock = _is_out_of_stock(structured, own_text)
    if isinstance(out_of_stock, Err):
        return out_of_stock
    prices = _prices(own_text)
    if isinstance(prices, Err):
        return prices
    if not out_of_stock.value and prices.value.card is None and prices.value.pix is None:
        return Err("the card price and the PIX price are missing from an available product")
    try:
        return Ok(
            ObservedListing(
                source_id=TERABYTE_ID,
                external_id=address.external_id,
                seller=_TERABYTE_SELLER,
                url=address.url,
                title=title,
                condition=condition_of(title, own_text, structured, is_open_box=False, undeclared=Condition.NEW),
                card_price=prices.value.card,
                pix_price=prices.value.pix,
                stock=0 if out_of_stock.value else None,
                seen_at=page.loaded_at,
                per_customer_limit=limit_per_customer(own_text),
                identifiers=_identifiers(structured, own_text, address),
            )
        )
    except ValueError:  # its message can quote the page
        return Err("the product data does not make a valid listing")


def _is_out_of_stock(structured: object, own_text: tuple[str, ...]) -> Result[bool, str]:
    """Any sign of being out of stock wins over the others."""
    if is_declared_out_of_stock(structured) or any(_SOLD_OUT.fullmatch(block) for block in own_text):
        return Ok(True)
    if schema_term_of(value_at(first_offer_of(structured), "availability")) in _IN_STOCK_AVAILABILITIES:
        return Ok(False)
    return Err("offers.availability in the JSON-LD is missing or unknown")


def _prices(own_text: tuple[str, ...]) -> Result[PagePrices, str]:
    """`offers.price` is not used: nothing in the page says whether it is the card or the PIX price."""
    shown = prices_in_text(own_text, _MEMBER_PROGRAMME)
    if isinstance(shown, Err):
        return shown
    return prices_of(
        ShownPrice("the card price", shown.value.regular_card),
        ShownPrice("the PIX price", shown.value.pix),
        own_text,
        _MEMBER_PROGRAMME,
    )


def _identifiers(structured: object, own_text: tuple[str, ...], address: ProductAddress) -> ListingIdentifiers:
    declared = _without_the_store_number(structured_identifiers(structured), address)
    return declared.or_else(_without_the_store_number(labelled_identifiers(own_text), address))


def _without_the_store_number(identifiers: ListingIdentifiers, address: ProductAddress) -> ListingIdentifiers:
    """Products are linked by brand and MPN, so Terabyte's own number as the MPN would link the wrong one."""
    return dataclasses.replace(identifiers, mpn=None) if identifiers.mpn == address.external_id else identifiers
