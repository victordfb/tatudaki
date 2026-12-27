"""The two pages a search result can be: a catalog product, with many sellers, or the item of one seller."""

import dataclasses
import re
from dataclasses import dataclass
from http import HTTPStatus

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing_details import ListingIdentifiers
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.embedded_data import (
    parse_json,
    structured_product_of,
    text_of,
    value_at,
)
from cava.core.collection.infrastructure.connectors.html_document import HtmlDocument
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_addresses import (
    ItemAddress,
    catalog_address_of,
    item_address_of,
)
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_offer import (
    ClosedOffer,
    amounts_shown_as_pix,
    item_id_of,
    listing_of,
    read_offer,
)
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_sellers_page import PRELOADED_STATE
from cava.core.collection.infrastructure.connectors.product_page_rules import (
    labelled_identifiers,
    limit_per_customer,
    structured_identifiers,
    text_of_the_product,
    with_labels_joined,
)
from cava.core.shared_kernel.result import Err, Ok, Result

_GONE_STATUSES = frozenset({HTTPStatus.NOT_FOUND, HTTPStatus.GONE})

_UNIVERSAL_CODE = r"\W*Código universal de produto"
_UNIVERSAL_CODE_ALONE = re.compile(rf"{_UNIVERSAL_CODE} ?:?", re.IGNORECASE)
_UNIVERSAL_CODE_LABEL = re.compile(rf"{_UNIVERSAL_CODE} ?:? ?(?P<code>[0-9]{{8,14}})\b", re.IGNORECASE)
_MERCADO_LIVRE_NUMBER = re.compile(r"MLB-?[0-9]+", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class CatalogProduct:
    """What the offers of a catalog product share."""

    title: str
    identifiers: ListingIdentifiers


def parse_catalog_page(page: LoadedPage) -> Result[CatalogProduct | ListingGone, ConnectorFailure]:
    """Only title and codes: the offer that the page features is one of those on the sellers page."""
    return _read_catalog_page(page).map_err(lambda problem: _unreadable(page, problem))


def parse_item_page(page: LoadedPage) -> Result[ObservedListing | ListingGone, ConnectorFailure]:
    return _read_item_page(page).map_err(lambda problem: _unreadable(page, problem))


def _unreadable(page: LoadedPage, problem: str) -> ConnectorFailure:
    return ConnectorFailure(FailureKind.UNREADABLE, f"{page.requested_url}: {problem}")


def _read_catalog_page(page: LoadedPage) -> Result[CatalogProduct | ListingGone, str]:
    requested, address = catalog_address_of(page.requested_url), catalog_address_of(page.final_url)
    if requested is None or address is None:
        return Err("the address did not lead to a catalog product")
    if (requested.origin, requested.catalog_id) != (address.origin, address.catalog_id):
        return Err("the address led to another product")
    if page.status in _GONE_STATUSES:
        return Ok(ListingGone())

    def leads_to_another_product(href: str) -> bool:
        target = catalog_address_of(href, page.final_url)
        is_another = target is not None and target.catalog_id != address.catalog_id
        return is_another or item_address_of(href, page.final_url) is not None

    document = HtmlDocument.parse(page.html)
    own_text = text_of_the_product(document, leads_to_another_product)
    return _title_and_codes(document, own_text)


def _read_item_page(page: LoadedPage) -> Result[ObservedListing | ListingGone, str]:
    requested, address = item_address_of(page.requested_url), item_address_of(page.final_url)
    if requested is None or address is None:
        return Err("the address did not lead to an item page")
    if (requested.origin, requested.item_id) != (address.origin, address.item_id):
        return Err("the address led to another item")
    if page.status in _GONE_STATUSES:
        return Ok(ListingGone())

    def leads_to_another_product(href: str) -> bool:
        target = item_address_of(href, page.final_url)
        is_another = target is not None and target.item_id != address.item_id
        return is_another or catalog_address_of(href, page.final_url) is not None

    document = HtmlDocument.parse(page.html)
    return _read_item(document, text_of_the_product(document, leads_to_another_product), address, page)


def _read_item(
    document: HtmlDocument, own_text: tuple[str, ...], address: ItemAddress, page: LoadedPage
) -> Result[ObservedListing | ListingGone, str]:
    data = value_at(parse_json(document.script_by_id(PRELOADED_STATE)), "initialState", "offer")
    if not isinstance(data, dict):
        return Err(f"initialState.offer is missing from {PRELOADED_STATE}")
    if item_id_of(data) != address.item_id:
        return Err("item_id is missing or differs from the address")
    offer = read_offer(data, amounts_shown_as_pix(own_text), undeclared_status=None)
    if isinstance(offer, Err):
        return offer
    if isinstance(offer.value, ClosedOffer):
        return Ok(ListingGone())
    product = _title_and_codes(document, own_text)
    if isinstance(product, Err):
        return product
    return listing_of(
        offer.value,
        title=product.value.title,
        url=address.url,
        seen_at=page.loaded_at,
        identifiers=product.value.identifiers,
        per_customer_limit=limit_per_customer(own_text),
    )


def _title_and_codes(document: HtmlDocument, own_text: tuple[str, ...]) -> Result[CatalogProduct, str]:
    structured = structured_product_of(document)
    if structured is None:
        return Err("the JSON-LD Product is missing")
    title = text_of(value_at(structured, "name"))
    if title is None:
        return Err("name is missing from the JSON-LD")
    declared = _without_the_store_number(structured_identifiers(structured))
    labelled = _without_the_store_number(labelled_identifiers(own_text))
    universal_code = ListingIdentifiers(gtin=_universal_code(own_text))
    return Ok(CatalogProduct(title, declared.or_else(labelled).or_else(universal_code)))


def _universal_code(own_text: tuple[str, ...]) -> str | None:
    blocks = with_labels_joined(own_text, _UNIVERSAL_CODE_ALONE)
    return next((match["code"] for block in blocks if (match := _UNIVERSAL_CODE_LABEL.match(block))), None)


def _without_the_store_number(identifiers: ListingIdentifiers) -> ListingIdentifiers:
    """Products are linked by brand and MPN, so Mercado Livre's own number as the MPN would link the wrong one."""
    is_store_number = identifiers.mpn is not None and _MERCADO_LIVRE_NUMBER.fullmatch(identifiers.mpn) is not None
    return dataclasses.replace(identifiers, mpn=None) if is_store_number else identifiers
