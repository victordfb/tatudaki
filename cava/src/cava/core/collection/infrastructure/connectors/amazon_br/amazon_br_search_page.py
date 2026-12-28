import re
from urllib.parse import quote, urlsplit

from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.amazon_br.amazon_br_addresses import HOST, product_address_of
from cava.core.collection.infrastructure.connectors.search_results_page import (
    NO_RESULTS,
    ProductLink,
    products_found,
    unreadable_search,
)
from cava.core.shared_kernel.result import Result

_SEARCH_PATH = "/s"
_NO_RESULTS = re.compile(rf"\bnenhum resultado para\b|{NO_RESULTS.pattern}", re.IGNORECASE)


def search_url(query: ProductQuery) -> str:
    return f"https://{HOST}{_SEARCH_PATH}?k={quote(' '.join(query.text.split()), safe='')}"


def parse_search_page(page: LoadedPage) -> Result[tuple[str, ...], ConnectorFailure]:
    address = urlsplit(page.final_url)
    if (address.hostname or "").lower() != HOST or address.path.rstrip("/") != _SEARCH_PATH:
        return unreadable_search(page, "the search led to another page")
    return products_found(page, lambda href: _product_link_of(href, page.final_url), no_results=_NO_RESULTS)


def _product_link_of(href: str, base_url: str) -> ProductLink | None:
    address = product_address_of(href, base_url)
    return None if address is None else ProductLink(address.asin, address.url)
