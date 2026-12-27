from cava.core.collection.domain.source import Source
from cava.core.collection.infrastructure.browser.page_reader import PageReader
from cava.core.collection.infrastructure.connectors.pichau.pichau_product_page import PICHAU_ID, parse_product_page
from cava.core.collection.infrastructure.connectors.pichau.pichau_search_page import parse_search_page, search_url
from cava.core.collection.infrastructure.connectors.product_pages_connector import ProductPagesConnector, SourcePages

PICHAU = Source(PICHAU_ID, "Pichau")

_PAGES = SourcePages(PICHAU.name, search_url, parse_search_page, parse_product_page)


class PichauConnector(ProductPagesConnector):
    """Reads Pichau without an account, so member prices are ignored (BR-COL-18)."""

    def __init__(self, reader: PageReader) -> None:
        super().__init__(reader, _PAGES)
