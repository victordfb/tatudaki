import re
from http import HTTPStatus
from urllib.parse import quote, urlsplit

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.html_document import HtmlDocument, HtmlElement
from cava.core.collection.infrastructure.connectors.kabum.kabum_product_page import product_address_of
from cava.core.shared_kernel.result import Err, Ok, Result

_HOST = "www.kabum.com.br"
_SEARCH_PATH = "/busca/"
_OUTSIDE_THE_RESULTS_TAGS = frozenset({"header", "footer", "nav", "aside"})
_NO_RESULTS = re.compile(
    r"\bnenhum (?:produto|resultado)(?: foi)? encontrado\b|\bnão encontramos (?:nenhum )?(?:produto|resultado)s?\b",
    re.IGNORECASE,
)


def search_url(query: ProductQuery) -> str:
    return f"https://{_HOST}{_SEARCH_PATH}{quote('-'.join(query.text.lower().split()), safe='')}"


def parse_search_page(page: LoadedPage) -> Result[tuple[str, ...], ConnectorFailure]:
    """The addresses of the products found, in page order and each one once."""
    if not urlsplit(page.final_url).path.startswith(_SEARCH_PATH):
        return _unreadable(page, "the search led to another page")
    results = HtmlDocument.parse(page.html).main
    # Checked before the links, because such a page recommends other products.
    if any(_NO_RESULTS.search(block) for block in results.text_blocks(excluding=_is_outside_the_results)):
        return Ok(())
    if page.status >= HTTPStatus.BAD_REQUEST:
        return _unreadable(page, f"the search answered HTTP {page.status}")
    url_by_product: dict[str, str] = {}
    for link in results.links(excluding=_is_outside_the_results):
        address = product_address_of(link, page.final_url)
        if address is not None and address.host == _HOST:
            url_by_product.setdefault(address.external_id, address.url)
    if not url_by_product:
        return _unreadable(page, "the page has neither product links nor the no-results message")
    return Ok(tuple(url_by_product.values()))


def _is_outside_the_results(element: HtmlElement) -> bool:
    return element.tag in _OUTSIDE_THE_RESULTS_TAGS


def _unreadable(page: LoadedPage, problem: str) -> Err[ConnectorFailure]:
    return Err(ConnectorFailure(FailureKind.UNREADABLE, f"{page.requested_url}: {problem}"))
