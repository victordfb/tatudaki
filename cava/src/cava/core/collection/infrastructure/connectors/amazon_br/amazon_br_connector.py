from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.source import Source
from cava.core.collection.infrastructure.browser.page_reader import PageReader
from cava.core.collection.infrastructure.connectors.amazon_br.amazon_br_product_page import (
    AMAZON_BR_ID,
    parse_product_page,
)
from cava.core.collection.infrastructure.connectors.amazon_br.amazon_br_search_page import parse_search_page, search_url
from cava.core.collection.infrastructure.connectors.amazon_br.amazon_br_shipping_page import (
    calculator_script as amazon_br_calculator_script,
)
from cava.core.collection.infrastructure.connectors.amazon_br.amazon_br_shipping_page import (
    parse_quote_page as amazon_br_parse_quote_page,
)
from cava.core.collection.infrastructure.connectors.product_pages_connector import (
    ProductPagesConnector,
    ShippingCalculatorPages,
    SourcePages,
)
from cava.core.shared_kernel.result import Result

AMAZON_BR = Source(AMAZON_BR_ID, "Amazon BR")

_PAGES = SourcePages(
    AMAZON_BR.name,
    search_url,
    parse_search_page,
    parse_product_page,
    ShippingCalculatorPages(amazon_br_calculator_script, amazon_br_parse_quote_page),
)


class AmazonBrConnector(ProductPagesConnector):
    """Reads Amazon BR without an account, so Prime prices are ignored (BR-COL-18)."""

    def __init__(self, reader: PageReader) -> None:
        super().__init__(reader, _PAGES)

    def refresh(self, listing: Listing) -> Result[ObservedListing | ListingGone, ConnectorFailure]:
        """A sold-out page names no seller, so the listing's own seller is the one that has run out (D9)."""
        return self._reader.read(listing.url).and_then(lambda page: parse_product_page(page, listing.seller))
