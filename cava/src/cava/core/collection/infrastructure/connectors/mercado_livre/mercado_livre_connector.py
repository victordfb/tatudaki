import dataclasses
import logging

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.source import Source
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage, PageReader
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_addresses import (
    CatalogAddress,
    CatalogId,
    ItemId,
    catalog_address_of,
)
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_offer import (
    MERCADO_LIVRE_ID,
    ClosedOffer,
    listing_of,
)
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_product_page import (
    CatalogProduct,
    parse_catalog_page,
    parse_item_page,
)
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_search_page import (
    parse_search_page,
    search_url,
)
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_sellers_list import SellersList
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_sellers_page import parse_sellers_page
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_shipping_page import (
    calculator_script as mercado_livre_calculator_script,
)
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_shipping_page import (
    parse_quote_page as mercado_livre_parse_quote_page,
)
from cava.core.collection.infrastructure.connectors.mercado_livre.top_sellers import top_sellers
from cava.core.collection.infrastructure.connectors.product_pages_connector import (
    ProductPagesConnector,
    ShippingCalculatorPages,
    SourcePages,
)
from cava.core.shared_kernel.result import Err, Ok, Result

MERCADO_LIVRE = Source(MERCADO_LIVRE_ID, "Mercado Livre")
MAX_SELLERS_PAGES = 5

_PAGES = SourcePages(
    MERCADO_LIVRE.name,
    search_url,
    parse_search_page,
    parse_item_page,
    ShippingCalculatorPages(mercado_livre_calculator_script, mercado_livre_parse_quote_page),
)

_logger = logging.getLogger(__name__)


class MercadoLivreConnector(ProductPagesConnector):
    """Reads Mercado Livre without an account, so there are no account coupons (BR-DSC-13) or subscriber prices.

    It remembers what it read, failures included, so that the listings of one product cost one read of its sellers
    and a page that fails is not asked for again. Like its reader, it must not outlive the run.
    """

    def __init__(self, reader: PageReader) -> None:
        super().__init__(reader, _PAGES)
        self._page_by_url: dict[str, Result[LoadedPage, ConnectorFailure]] = {}
        self._sellers_by_product: dict[CatalogId, Result[SellersList | ListingGone, ConnectorFailure]] = {}

    def refresh(self, listing: Listing) -> Result[ObservedListing | ListingGone, ConnectorFailure]:
        """A listing found in the catalog is looked up in the sellers list, which shows every seller at once."""
        catalog = catalog_address_of(listing.url)
        if catalog is None:
            return super().refresh(listing)
        return self._sellers_of(catalog).and_then(lambda sellers: _refreshed(listing, catalog, sellers))

    def _listings_at(self, url: str) -> Result[tuple[ObservedListing, ...], ConnectorFailure]:
        catalog = catalog_address_of(url)
        if catalog is None:
            return super()._listings_at(url)
        product = _naming_the_page(url, self._page_at(url).and_then(parse_catalog_page))
        if isinstance(product, Err):
            return product
        found = product.value
        if isinstance(found, ListingGone):
            return Ok(())
        return self._sellers_of(catalog).and_then(lambda sellers: _best_offers(found, catalog, sellers))

    def _read_product(self, url: str) -> Result[ObservedListing | ListingGone, ConnectorFailure]:
        return _naming_the_page(url, self._page_at(url).and_then(parse_item_page))

    def _page_at(self, url: str) -> Result[LoadedPage, ConnectorFailure]:
        if url not in self._page_by_url:
            self._page_by_url[url] = self._reader.read(url)
        return self._page_by_url[url]

    def _sellers_of(self, catalog: CatalogAddress) -> Result[SellersList | ListingGone, ConnectorFailure]:
        """`ListingGone` when the product itself no longer exists."""
        if catalog.catalog_id not in self._sellers_by_product:
            self._sellers_by_product[catalog.catalog_id] = self._read_sellers(catalog)
        return self._sellers_by_product[catalog.catalog_id]

    def _read_sellers(self, catalog: CatalogAddress) -> Result[SellersList | ListingGone, ConnectorFailure]:
        sellers = SellersList()
        for number in range(1, MAX_SELLERS_PAGES + 1):
            url = catalog.sellers_url(number)
            answer = _naming_the_page(url, self._page_at(url).and_then(parse_sellers_page))
            if isinstance(answer, Err):
                return answer
            if isinstance(answer.value, ListingGone):
                if number == 1:
                    return Ok(ListingGone())
                return Err(_unreadable(url, "a later page of the sellers list does not exist"))
            known_items = sellers.item_count
            sellers = sellers.with_page(answer.value)
            if sellers.is_complete or sellers.item_count == known_items:
                break
        _log_what_is_missing(catalog, sellers)
        return Ok(sellers)


def _best_offers(
    product: CatalogProduct, catalog: CatalogAddress, sellers: SellersList | ListingGone
) -> Result[tuple[ObservedListing, ...], ConnectorFailure]:
    if isinstance(sellers, ListingGone):
        return Err(_unreadable(catalog.sellers_url(), "the product exists and its sellers list does not"))
    if not sellers.has_readable_offer and not sellers.is_empty:
        return Err(_unreadable(catalog.sellers_url(), f"no offer can be read: {_first_problem_of(sellers)}"))
    listings: list[ObservedListing] = []
    for offer, seen_at in sellers.open_offers():
        listing = listing_of(
            offer,
            title=product.title,
            url=catalog.offer_url(offer.item_id),
            seen_at=seen_at,
            identifiers=product.identifiers,
        )
        if isinstance(listing, Err):
            return Err(_unreadable(catalog.sellers_url(), listing.error))
        listings.append(listing.value)
    return Ok(top_sellers(tuple(listings)))


def _refreshed(
    listing: Listing, catalog: CatalogAddress, sellers: SellersList | ListingGone
) -> Result[ObservedListing | ListingGone, ConnectorFailure]:
    """Title and codes stay as they are, because a sellers page does not show them."""
    if isinstance(sellers, ListingGone):
        return Ok(sellers)
    item_id = ItemId(listing.external_id)
    listed = sellers.find(item_id)
    if listed is None:
        if sellers.is_complete and not sellers.problems:
            return Ok(ListingGone())
        return Err(_unreadable(catalog.sellers_url(), f"{item_id} is not in the part of the list that can be read"))
    if isinstance(listed.offer, Err):
        return Err(_unreadable(catalog.sellers_url(), f"{item_id}: {listed.offer.error}"))
    if isinstance(listed.offer.value, ClosedOffer):
        return Ok(ListingGone())
    return listing_of(
        listed.offer.value,
        title=listing.title,
        url=catalog.offer_url(item_id),
        seen_at=listed.seen_at,
        identifiers=listing.identifiers,
    ).map_err(lambda problem: _unreadable(catalog.sellers_url(), problem))


def _log_what_is_missing(catalog: CatalogAddress, sellers: SellersList) -> None:
    if sellers.problems:
        _logger.warning(
            "Skipped %d unreadable offers of %s: %s", len(sellers.problems), catalog.url, _first_problem_of(sellers)
        )
    if not sellers.is_complete:
        _logger.warning("Read %d of the %d offers of %s", len(sellers.listed), sellers.total, catalog.url)


def _first_problem_of(sellers: SellersList) -> str:
    return next(iter(sellers.problems), "the list has offers and the page shows none")


def _naming_the_page[T](url: str, answer: Result[T, ConnectorFailure]) -> Result[T, ConnectorFailure]:
    """So that a run counts one page that fails for several listings as one sign (BR-COL-6)."""
    return answer.map_err(lambda failure: dataclasses.replace(failure, page=url))


def _unreadable(url: str, problem: str) -> ConnectorFailure:
    return ConnectorFailure(FailureKind.UNREADABLE, f"{url}: {problem}", page=url)
