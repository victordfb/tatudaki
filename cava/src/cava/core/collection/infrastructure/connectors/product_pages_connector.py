import logging
from collections.abc import Callable
from dataclasses import dataclass

from cava.core.collection.domain.collection_run import MAX_CONSECUTIVE_FAILED_READS
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.connector_health import ConnectorHealth
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.domain.shipping import BasketItem, Cep, ShippingQuote
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage, PageReader
from cava.core.shared_kernel.result import Err, Ok, Result

MAX_PRODUCTS_PER_SEARCH = 5

_logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SourcePages:
    """What differs from one source to another: its addresses and how its pages are read."""

    source_name: str
    search_url: Callable[[ProductQuery], str]
    parse_search_page: Callable[[LoadedPage], Result[tuple[str, ...], ConnectorFailure]]
    parse_product_page: Callable[[LoadedPage], Result[ObservedListing | ListingGone, ConnectorFailure]]


class ProductPagesConnector:
    """A `SourceConnector` for a store with a results page that leads to one page per product."""

    def __init__(self, reader: PageReader, pages: SourcePages) -> None:
        self._reader = reader
        self._pages = pages
        self._last_read_failed = False

    def search(self, query: ProductQuery) -> Result[tuple[ObservedListing, ...], ConnectorFailure]:
        """Opens the page of each product found: the results page shows neither product codes nor the limit."""
        results = self._reader.read(self._pages.search_url(query))
        return self._remembering_health(results.and_then(self._pages.parse_search_page).and_then(self._read_products))

    def refresh(self, listing: Listing) -> Result[ObservedListing | ListingGone, ConnectorFailure]:
        return self._remembering_health(self._read_product(listing.url))

    def shipping_quote(
        self, basket: tuple[BasketItem, ...], cep: Cep
    ) -> Result[ShippingQuote | None, ConnectorFailure]:
        # Not Ok(None), which would mean that the source does not deliver there.
        detail = f"{self._pages.source_name} shipping quotes are not available yet"
        return Err(ConnectorFailure(FailureKind.UNEXPECTED, detail))

    def health(self) -> ConnectorHealth:
        return ConnectorHealth.FAILING if self._last_read_failed else ConnectorHealth.HEALTHY

    def _read_products(self, urls: tuple[str, ...]) -> Result[tuple[ObservedListing, ...], ConnectorFailure]:
        """Skips the pages that cannot be read; it fails only when no page gave an answer worth keeping."""
        observations: list[ObservedListing] = []
        last_failure: ConnectorFailure | None = None
        consecutive_failures = 0
        for url in urls[:MAX_PRODUCTS_PER_SEARCH]:
            match self._listings_at(url):
                case Err(failure):
                    _logger.warning("Skipped a search result: %s (%s)", failure.detail, failure.kind)
                    last_failure = failure
                    consecutive_failures += 1
                    if consecutive_failures == MAX_CONSECUTIVE_FAILED_READS:
                        break
                case Ok(listings):
                    consecutive_failures = 0
                    observations.extend(listings)
        if last_failure is not None and not observations:
            return Err(last_failure)
        return Ok(tuple(observations))

    def _listings_at(self, url: str) -> Result[tuple[ObservedListing, ...], ConnectorFailure]:
        """What one search result offers: a store sells it once, and a marketplace overrides this."""
        return self._read_product(url).map(lambda answer: (answer,) if isinstance(answer, ObservedListing) else ())

    def _read_product(self, url: str) -> Result[ObservedListing | ListingGone, ConnectorFailure]:
        return self._reader.read(url).and_then(self._pages.parse_product_page)

    def _remembering_health[T](self, answer: Result[T, ConnectorFailure]) -> Result[T, ConnectorFailure]:
        self._last_read_failed = isinstance(answer, Err)
        return answer
