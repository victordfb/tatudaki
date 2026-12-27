from urllib.parse import quote, urlsplit

from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.html_document import HtmlElement
from cava.core.collection.infrastructure.connectors.pichau.pichau_product_page import product_address_of
from cava.core.collection.infrastructure.connectors.search_results_page import (
    ProductLink,
    products_found,
    unreadable_search,
)
from cava.core.shared_kernel.result import Result

_HOST = "www.pichau.com.br"
_SEARCH_PATH = "/search"
_PRODUCT_LINK_MARK = "list-product"


def search_url(query: ProductQuery) -> str:
    return f"https://{_HOST}{_SEARCH_PATH}?q={quote(' '.join(query.text.split()), safe='')}"


def parse_search_page(page: LoadedPage) -> Result[tuple[str, ...], ConnectorFailure]:
    address = urlsplit(page.final_url)
    if address.netloc.lower() != _HOST or address.path.rstrip("/") != _SEARCH_PATH:
        return unreadable_search(page, "the search led to another page")
    return products_found(page, lambda href: _product_link_of(href, page.final_url), _is_marked_as_product)


def _product_link_of(href: str, base_url: str) -> ProductLink | None:
    address = product_address_of(href, base_url)
    return ProductLink(address.slug, address.url) if address is not None and address.host == _HOST else None


def _is_marked_as_product(link: HtmlElement) -> bool:
    """The address alone cannot tell a product from a category."""
    return link.attributes.get("data-cy") == _PRODUCT_LINK_MARK
