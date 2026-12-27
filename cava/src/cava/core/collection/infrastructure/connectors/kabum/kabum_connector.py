import logging

from cava.core.collection.domain.collection_run import MAX_CONSECUTIVE_FAILED_READS
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.connector_health import ConnectorHealth
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.domain.shipping import BasketItem, Cep, ShippingQuote
from cava.core.collection.domain.source import Source
from cava.core.collection.infrastructure.browser.page_reader import PageReader
from cava.core.collection.infrastructure.connectors.kabum.kabum_product_page import KABUM_ID, parse_product_page
from cava.core.collection.infrastructure.connectors.kabum.kabum_search_page import parse_search_page, search_url
from cava.core.shared_kernel.result import Err, Ok, Result

KABUM = Source(KABUM_ID, "Kabum")
MAX_PRODUCTS_PER_SEARCH = 5

_logger = logging.getLogger(__name__)


class KabumConnector:
    """Reads Kabum without an account, so member prices are ignored (BR-COL-18)."""

    def __init__(self, reader: PageReader) -> None:
        self._reader = reader
        self._last_read_failed = False

    def search(self, query: ProductQuery) -> Result[tuple[ObservedListing, ...], ConnectorFailure]:
        """Opens the page of each product found: the results page shows neither product codes nor the limit."""
        found = self._reader.read(search_url(query)).and_then(parse_search_page).and_then(self._read_products)
        return self._remembering_health(found)

    def refresh(self, listing: Listing) -> Result[ObservedListing | ListingGone, ConnectorFailure]:
        return self._remembering_health(self._read_product(listing.url))

    def shipping_quote(
        self, basket: tuple[BasketItem, ...], cep: Cep
    ) -> Result[ShippingQuote | None, ConnectorFailure]:
        # Not Ok(None), which would mean that Kabum does not deliver there.
        return Err(ConnectorFailure(FailureKind.UNEXPECTED, "Kabum shipping quotes are not available yet"))

    def health(self) -> ConnectorHealth:
        return ConnectorHealth.FAILING if self._last_read_failed else ConnectorHealth.HEALTHY

    def _read_products(self, urls: tuple[str, ...]) -> Result[tuple[ObservedListing, ...], ConnectorFailure]:
        """Skips the pages that cannot be read; it fails only when no page gave an answer worth keeping."""
        observations: list[ObservedListing] = []
        last_failure: ConnectorFailure | None = None
        consecutive_failures = 0
        for url in urls[:MAX_PRODUCTS_PER_SEARCH]:
            match self._read_product(url):
                case Err(failure):
                    _logger.warning("Skipped a search result: %s (%s)", failure.detail, failure.kind)
                    last_failure = failure
                    consecutive_failures += 1
                    if consecutive_failures == MAX_CONSECUTIVE_FAILED_READS:
                        break
                case Ok(answer):
                    consecutive_failures = 0
                    if isinstance(answer, ObservedListing):
                        observations.append(answer)
        if last_failure is not None and not observations:
            return Err(last_failure)
        return Ok(tuple(observations))

    def _read_product(self, url: str) -> Result[ObservedListing | ListingGone, ConnectorFailure]:
        return self._reader.read(url).and_then(parse_product_page)

    def _remembering_health[T](self, answer: Result[T, ConnectorFailure]) -> Result[T, ConnectorFailure]:
        self._last_read_failed = isinstance(answer, Err)
        return answer
