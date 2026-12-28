import logging
from collections.abc import Callable
from dataclasses import dataclass

from cava.core.collection.domain.collection_run import MAX_CONSECUTIVE_FAILED_READS
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.domain.shipping import BasketItem, Cep, ShippingQuote
from cava.core.collection.infrastructure.browser.calculator_script import CalculatorScript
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
    shipping_calculator: ShippingCalculatorPages | None = None  # None: the source has no calculator to read


@dataclass(frozen=True, slots=True)
class ShippingCalculatorPages:
    """How a source's calculator is driven and read; the browser steps are shared by every source."""

    script_for: Callable[[tuple[BasketItem, ...], Cep], Result[CalculatorScript, ConnectorFailure]]
    parse_quote_page: Callable[[LoadedPage], Result[ShippingQuote | None, ConnectorFailure]]


class ProductPagesConnector:
    """A `SourceConnector` for a store with a results page that leads to one page per product."""

    def __init__(self, reader: PageReader, pages: SourcePages) -> None:
        self._reader = reader
        self._pages = pages

    def search(self, query: ProductQuery) -> Result[tuple[ObservedListing, ...], ConnectorFailure]:
        """Opens the page of each product found: the results page shows neither product codes nor the limit."""
        results = self._reader.read(self._pages.search_url(query))
        return results.and_then(self._pages.parse_search_page).and_then(self._read_products)

    def refresh(self, listing: Listing) -> Result[ObservedListing | ListingGone, ConnectorFailure]:
        return self._read_product(listing.url)

    def shipping_quote(
        self, basket: tuple[BasketItem, ...], cep: Cep
    ) -> Result[ShippingQuote | None, ConnectorFailure]:
        """Runs the source's calculator script and reads its answer. A failure never changes the source's health."""
        if not basket:
            return Err(ConnectorFailure(FailureKind.UNEXPECTED, "a shipping quote needs at least one item"))
        calculator = self._pages.shipping_calculator
        if calculator is None:
            # Not Ok(None), which would mean that the source does not deliver there.
            detail = f"{self._pages.source_name} has no shipping calculator to read"
            return Err(ConnectorFailure(FailureKind.UNEXPECTED, detail))
        return calculator.script_for(basket, cep).and_then(self._reader.run).and_then(calculator.parse_quote_page)

    def _read_products(self, urls: tuple[str, ...]) -> Result[tuple[ObservedListing, ...], ConnectorFailure]:
        """Skips the pages that cannot be read; it fails only when no page gave an answer worth keeping,
        or at the first human check, whatever was read before (BR-COL-8)."""
        observations: list[ObservedListing] = []
        last_failure: ConnectorFailure | None = None
        consecutive_failures = 0
        for url in urls[:MAX_PRODUCTS_PER_SEARCH]:
            match self._listings_at(url):
                case Err(ConnectorFailure(kind=FailureKind.HUMAN_CHECK)) as human_check:
                    return human_check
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
