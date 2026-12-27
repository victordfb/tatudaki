from datetime import datetime

import pytest

from cava.core.collection.domain.connector_failure import FailureKind
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.pichau.pichau_search_page import parse_search_page, search_url
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.result import Err, Ok
from tests.conftest import pichau_page

SITE = "https://www.pichau.com.br"
SEARCH_URL = f"{SITE}/search?q=Ryzen%205%207600"


def loaded(html: str, *, final_url: str = SEARCH_URL, status: int = 200) -> LoadedPage:
    return LoadedPage(SEARCH_URL, final_url, status, html, datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE))


@pytest.mark.parametrize(
    ("text", "query"),
    [
        ("Ryzen 5 7600", "Ryzen%205%207600"),
        ("  Ryzen   5\t7600 ", "Ryzen%205%207600"),
        ("Memória DDR5", "Mem%C3%B3ria%20DDR5"),
        ("cabo & fonte", "cabo%20%26%20fonte"),
        ("#1 100%", "%231%20100%25"),
        ("a+b=1/2?", "a%2Bb%3D1%2F2%3F"),
        ("0730143314442", "0730143314442"),
    ],
)
def test_the_search_address(text: str, query: str) -> None:
    assert search_url(ProductQuery(text)) == f"{SITE}/search?q={query}"


def test_products_come_in_page_order_and_once() -> None:
    # The page also links the menu, a banner, a category, a sponsored product, another shop and the next page.
    expected = [f"{SITE}/processador-amd-ryzen-5-7600"]
    expected += [f"{SITE}/processador-exemplo-{number}" for number in range(2, 8)]

    assert parse_search_page(loaded(pichau_page("search_results"))) == Ok(tuple(expected))


@pytest.mark.parametrize(
    "link",
    [
        '<a href="/processadores">',
        '<a data-cy="list-category" href="/processadores">',
        '<a data-cy="list-product" href="/hardware/processadores">',
        '<a data-cy="list-product" href="/">',
        '<a data-cy="list-product">',
        '<a data-cy="list-product" href="https://www.example.com/x">',
        '<a data-cy="list-product" href="//www.example.com/x">',
        '<a data-cy="list-product" href="https://www.pichau.com.br.example.com/x">',
        '<a data-cy="list-product" href="https://www.pichau.com.br@example.com/x">',
        '<a data-cy="list-product" href="https://blog.pichau.com.br/x">',
        '<a data-cy="list-product" href="javascript:void(0)">',
        '<a data-cy="list-product" href="https://[broken/x">',
        '<a data-cy="list-product" href="/x\ud83d">',  # half an emoji: the address could be neither read nor stored
    ],
)
def test_only_marked_product_links_of_pichau_are_followed(link: str) -> None:
    html = f'<main>{link}a</a><a data-cy="list-product" href="/y">b</a></main>'

    assert parse_search_page(loaded(html)) == Ok((f"{SITE}/y",))


def test_no_results_is_an_empty_answer_in_spite_of_recommendations() -> None:
    assert parse_search_page(loaded(pichau_page("search_no_results"))) == Ok(())


@pytest.mark.parametrize(
    "page",
    [
        loaded(""),
        loaded("<main><h1>MARKER</h1><a href='/hardware'>MARKER</a></main>"),
        loaded('<nav><a data-cy="list-product" href="/x">MARKER</a></nav>'),
        loaded(pichau_page("search_results"), final_url=f"{SITE}/"),
        loaded(pichau_page("search_results"), final_url=f"{SITE}/processador-amd-ryzen-5-7600"),
        loaded(pichau_page("search_no_results"), final_url=f"{SITE}/processadores"),
        loaded(pichau_page("search_results"), final_url="https://www.example.com/search?q=x"),
        loaded(pichau_page("search_results"), status=404),
    ],
    ids=[
        "empty",
        "unmarked links",
        "menu only",
        "home page",
        "product page",
        "category without results",
        "another site",
        "error status",
    ],
)
def test_a_page_that_is_not_an_answer_is_unreadable(page: LoadedPage) -> None:
    result = parse_search_page(page)

    assert isinstance(result, Err)
    assert result.error.kind is FailureKind.UNREADABLE
    assert result.error.detail.startswith(f"{SEARCH_URL}: ")
    assert "MARKER" not in result.error.detail
