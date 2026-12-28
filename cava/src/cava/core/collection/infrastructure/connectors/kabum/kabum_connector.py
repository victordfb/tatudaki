from cava.core.collection.domain.source import Source
from cava.core.collection.infrastructure.browser.page_reader import PageReader
from cava.core.collection.infrastructure.connectors.kabum.kabum_product_page import KABUM_ID, parse_product_page
from cava.core.collection.infrastructure.connectors.kabum.kabum_search_page import parse_search_page, search_url
from cava.core.collection.infrastructure.connectors.kabum.kabum_shipping_page import (
    calculator_script as kabum_calculator_script,
)
from cava.core.collection.infrastructure.connectors.kabum.kabum_shipping_page import (
    parse_quote_page as kabum_parse_quote_page,
)
from cava.core.collection.infrastructure.connectors.product_pages_connector import (
    ProductPagesConnector,
    ShippingCalculatorPages,
    SourcePages,
)

KABUM = Source(KABUM_ID, "Kabum")

_PAGES = SourcePages(
    KABUM.name,
    search_url,
    parse_search_page,
    parse_product_page,
    ShippingCalculatorPages(kabum_calculator_script, kabum_parse_quote_page),
)


class KabumConnector(ProductPagesConnector):
    """Reads Kabum without an account, so member prices are ignored (BR-COL-18)."""

    def __init__(self, reader: PageReader) -> None:
        super().__init__(reader, _PAGES)
