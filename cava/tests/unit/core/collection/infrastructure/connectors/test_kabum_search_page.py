from datetime import datetime

import pytest

from cava.core.collection.domain.connector_failure import FailureKind
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.kabum.kabum_search_page import parse_search_page, search_url
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.result import Err, Ok
from tests.conftest import kabum_page

SITE = "https://www.kabum.com.br"
SEARCH_URL = f"{SITE}/busca/ryzen-5-7600"


def loaded(html: str, *, final_url: str = SEARCH_URL, status: int = 200) -> LoadedPage:
    return LoadedPage(SEARCH_URL, final_url, status, html, datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE))


@pytest.mark.parametrize(
    ("text", "path"),
    [
        ("Ryzen 5 7600", "ryzen-5-7600"),
        ("  Ryzen   5\t7600 ", "ryzen-5-7600"),
        ("Memória DDR5", "mem%C3%B3ria-ddr5"),
        ("cabo 1/2", "cabo-1%2F2"),
        ("o que é? #1 100%", "o-que-%C3%A9%3F-%231-100%25"),
        ("0730143314442", "0730143314442"),
    ],
)
def test_the_search_address(text: str, path: str) -> None:
    assert search_url(ProductQuery(text)) == f"{SITE}/busca/{path}"


def test_products_come_in_page_order_and_once() -> None:
    # The page also links the menu, a sponsored product, another shop, the next page and the footer.
    expected = [f"{SITE}/produto/520369/processador-amd-ryzen-5-7600"]
    expected += [f"{SITE}/produto/30000{number}/processador-exemplo-{number}" for number in range(2, 8)]

    assert parse_search_page(loaded(kabum_page("search_results"))) == Ok(tuple(expected))


@pytest.mark.parametrize(
    "link",
    [
        "https://www.example.com/produto/1/x",
        "//www.example.com/produto/1/x",
        "https://www.kabum.com.br.example.com/produto/1/x",
        "https://www.kabum.com.br@example.com/produto/1/x",
        "https://blog.kabum.com.br/produto/1/x",
        "javascript:void(0)",
        "/produto/abc/x",
        "/categoria/produto/1/x",
        "https://[broken/produto/1/x",
        "/produto/1/x\ud83d",  # half an emoji: the address could be neither read nor stored
    ],
)
def test_only_product_links_of_kabum_are_followed(link: str) -> None:
    html = f'<main><a href="{link}">a</a><a href="/produto/2/y">b</a></main>'

    assert parse_search_page(loaded(html)) == Ok((f"{SITE}/produto/2/y",))


def test_no_results_is_an_empty_answer_in_spite_of_recommendations() -> None:
    assert parse_search_page(loaded(kabum_page("search_no_results"))) == Ok(())


@pytest.mark.parametrize(
    "page",
    [
        loaded(""),
        loaded("<main><h1>MARKER</h1><a href='/hardware'>MARKER</a></main>"),
        loaded('<nav><a href="/produto/1/x">MARKER</a></nav>'),
        loaded(kabum_page("search_results"), final_url=f"{SITE}/"),
        loaded(kabum_page("search_results"), final_url=f"{SITE}/produto/520369/x"),
        loaded(kabum_page("search_results"), status=404),
    ],
    ids=["empty", "unknown page", "menu only", "home page", "product page", "error status"],
)
def test_a_page_that_is_not_an_answer_is_unreadable(page: LoadedPage) -> None:
    result = parse_search_page(page)

    assert isinstance(result, Err)
    assert result.error.kind is FailureKind.UNREADABLE
    assert result.error.detail.startswith(f"{SEARCH_URL}: ")
    assert "MARKER" not in result.error.detail
