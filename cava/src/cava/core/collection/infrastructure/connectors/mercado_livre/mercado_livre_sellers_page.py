from dataclasses import dataclass
from datetime import datetime
from http import HTTPStatus

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.observation import ListingGone
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.embedded_data import parse_json, value_at
from cava.core.collection.infrastructure.connectors.html_document import HtmlDocument
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_addresses import (
    CatalogAddress,
    ItemId,
    catalog_address_of,
    sellers_address_of,
)
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_offer import (
    ClosedOffer,
    Offer,
    amounts_shown_as_pix,
    item_id_of,
    read_offer,
)
from cava.core.collection.infrastructure.connectors.product_page_rules import text_of_the_product
from cava.core.shared_kernel.result import Err, Ok, Result

PRELOADED_STATE = "__PRELOADED_STATE__"

_GONE_STATUSES = frozenset({HTTPStatus.NOT_FOUND, HTTPStatus.GONE})


@dataclass(frozen=True, slots=True)
class ListedOffer:
    item_id: ItemId | None  # None: the offer does not even say which item it is
    offer: Result[Offer | ClosedOffer, str]
    seen_at: datetime


@dataclass(frozen=True, slots=True)
class SellersPage:
    offers: tuple[ListedOffer, ...]
    total: int  # offers in the whole list, not only on this page


def parse_sellers_page(page: LoadedPage) -> Result[SellersPage | ListingGone, ConnectorFailure]:
    """One page of the offers of a catalog product. An unreadable offer does not hide the others."""
    return _read_page(page).map_err(
        lambda problem: ConnectorFailure(FailureKind.UNREADABLE, f"{page.requested_url}: {problem}")
    )


def _read_page(page: LoadedPage) -> Result[SellersPage | ListingGone, str]:
    requested, address = sellers_address_of(page.requested_url), sellers_address_of(page.final_url)
    if requested is None or address is None:
        return Err("the address did not lead to a sellers page")
    if (requested.origin, requested.catalog_id) != (address.origin, address.catalog_id):
        return Err("the address led to the sellers of another product")
    if page.status in _GONE_STATUSES:
        return Ok(ListingGone())
    document = HtmlDocument.parse(page.html)
    sellers = value_at(parse_json(document.script_by_id(PRELOADED_STATE)), "initialState", "sellers")
    results = value_at(sellers, "results")
    if not isinstance(results, list):
        return Err(f"initialState.sellers.results is missing from {PRELOADED_STATE}")
    total = value_at(sellers, "paging", "total")
    if isinstance(total, bool) or not isinstance(total, int) or total < 0:
        return Err(f"initialState.sellers.paging.total is missing from {PRELOADED_STATE}")
    if total < len({item_id_of(data) for data in results}):
        return Err("initialState.sellers.paging.total is below the number of offers on the page")
    shown_as_pix = amounts_shown_as_pix(
        text_of_the_product(document, lambda href: _is_another_product(href, address, page.final_url))
    )
    return Ok(
        SellersPage(
            tuple(
                ListedOffer(
                    item_id_of(data), read_offer(data, shown_as_pix, undeclared_status="active"), page.loaded_at
                )
                for data in results
            ),
            total,
        )
    )


def _is_another_product(href: str, address: CatalogAddress, base_url: str) -> bool:
    target = catalog_address_of(href, base_url)
    return target is not None and target.catalog_id != address.catalog_id
