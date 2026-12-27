from cava.core.collection.domain.source import Source
from cava.core.collection.infrastructure.browser.page_reader import PageReader
from cava.core.collection.infrastructure.connectors.product_pages_connector import ProductPagesConnector, SourcePages
from cava.core.collection.infrastructure.connectors.terabyte.terabyte_product_page import (
    TERABYTE_ID,
    parse_product_page,
)
from cava.core.collection.infrastructure.connectors.terabyte.terabyte_search_page import parse_search_page, search_url

TERABYTE = Source(TERABYTE_ID, "Terabyte")

_PAGES = SourcePages(TERABYTE.name, search_url, parse_search_page, parse_product_page)


class TerabyteConnector(ProductPagesConnector):
    """Reads Terabyte without an account, so member prices are ignored (BR-COL-18)."""

    def __init__(self, reader: PageReader) -> None:
        super().__init__(reader, _PAGES)
