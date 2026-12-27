from urllib.parse import quote, urlsplit

from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.numbered_product_address import product_address_of
from cava.core.collection.infrastructure.connectors.search_results_page import (
    ProductLink,
    products_found,
    unreadable_search,
)
from cava.core.shared_kernel.result import Result

_HOST = "www.terabyteshop.com.br"
_SEARCH_PATH = "/busca"


def search_url(query: ProductQuery) -> str:
    return f"https://{_HOST}{_SEARCH_PATH}?str={quote(' '.join(query.text.split()), safe='')}"


def parse_search_page(page: LoadedPage) -> Result[tuple[str, ...], ConnectorFailure]:
    address = urlsplit(page.final_url)
    if address.netloc.lower() != _HOST or not f"{address.path}/".startswith(f"{_SEARCH_PATH}/"):
        return unreadable_search(page, "the search led to another page")
    return products_found(page, lambda href: _product_link_of(href, page.final_url))


def _product_link_of(href: str, base_url: str) -> ProductLink | None:
    address = product_address_of(href, base_url)
    return ProductLink(address.external_id, address.url) if address is not None and address.host == _HOST else None
