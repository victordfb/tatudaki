"""Which products a results page leads to. Host and path of the search itself stay with each source."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from http import HTTPStatus

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.html_document import HtmlDocument, HtmlElement
from cava.core.shared_kernel.result import Err, Ok, Result

_OUTSIDE_THE_RESULTS_TAGS = frozenset({"header", "footer", "nav", "aside"})
NO_RESULTS = re.compile(
    r"\bnenhum (?:produto|resultado)(?: foi)? encontrado\b|\bnão encontramos (?:nenhum )?(?:produto|resultado)s?\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class ProductLink:
    product: str  # what tells one product from another at the source
    url: str


def products_found(
    page: LoadedPage,
    product_link_of: Callable[[str], ProductLink | None],
    is_marked_as_product: Callable[[HtmlElement], bool] = lambda _: True,
    no_results: re.Pattern[str] = NO_RESULTS,
) -> Result[tuple[str, ...], ConnectorFailure]:
    """The addresses of the products found, in page order and each one once.

    `product_link_of` receives an `href` and gives None when it does not lead to a product of the source.
    """
    results = HtmlDocument.parse(page.html).main
    # Checked before the links, because such a page recommends other products.
    if any(no_results.search(block) for block in results.text_blocks(excluding=_is_outside_the_results)):
        return Ok(())
    if page.status >= HTTPStatus.BAD_REQUEST:
        return unreadable_search(page, f"the search answered HTTP {page.status}")
    url_by_product: dict[str, str] = {}
    for href in results.links(excluding=_is_outside_the_results, only=is_marked_as_product):
        link = product_link_of(href)
        if link is not None:
            url_by_product.setdefault(link.product, link.url)
    if not url_by_product:
        return unreadable_search(page, "the page has neither product links nor the no-results message")
    return Ok(tuple(url_by_product.values()))


def unreadable_search(page: LoadedPage, problem: str) -> Err[ConnectorFailure]:
    return Err(ConnectorFailure(FailureKind.UNREADABLE, f"{page.requested_url}: {problem}"))


def _is_outside_the_results(element: HtmlElement) -> bool:
    return element.tag in _OUTSIDE_THE_RESULTS_TAGS
