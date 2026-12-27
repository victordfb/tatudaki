import re
from urllib.parse import quote

from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_addresses import (
    catalog_address_of,
    host_of,
    item_address_of,
)
from cava.core.collection.infrastructure.connectors.search_results_page import (
    NO_RESULTS,
    ProductLink,
    products_found,
    unreadable_search,
)
from cava.core.shared_kernel.result import Result

_SEARCH_HOST = "lista.mercadolivre.com.br"
_CATALOG_ORIGIN = "https://www.mercadolivre.com.br"
_ITEM_ORIGIN = "https://produto.mercadolivre.com.br"

_NO_RESULTS = re.compile(
    rf"\bnão há anúncios que correspond[ae]m à sua busca\b|{NO_RESULTS.pattern}",
    re.IGNORECASE,
)


def search_url(query: ProductQuery) -> str:
    return f"https://{_SEARCH_HOST}/{quote('-'.join(query.text.lower().split()), safe='')}"


def parse_search_page(page: LoadedPage) -> Result[tuple[str, ...], ConnectorFailure]:
    """Any path of the search host is accepted, because a search may be led to a category."""
    if host_of(page.final_url) != _SEARCH_HOST:
        return unreadable_search(page, "the search led to another site")
    return products_found(page, lambda href: _product_link_of(href, page.final_url), no_results=_NO_RESULTS)


def _product_link_of(href: str, base_url: str) -> ProductLink | None:
    catalog = catalog_address_of(href, base_url)
    if catalog is not None:
        # The kind is part of the key: a catalog product and an item could have the same id.
        return ProductLink(f"catalog {catalog.catalog_id}", catalog.url) if catalog.origin == _CATALOG_ORIGIN else None
    item = item_address_of(href, base_url)
    if item is None or item.origin != _ITEM_ORIGIN:
        return None
    return ProductLink(f"item {item.item_id}", item.url)
