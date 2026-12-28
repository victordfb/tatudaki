from datetime import datetime

import pytest

from cava.core.collection.domain.connector_failure import FailureKind
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.amazon_br.amazon_br_search_page import parse_search_page, search_url
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.result import Err, Ok
from tests.conftest import amazon_br_page

SITE = "https://www.amazon.com.br"
SEARCH_URL = f"{SITE}/s?k=Ryzen%205%207600"


def loaded(html: str, *, final_url: str = SEARCH_URL, status: int = 200) -> LoadedPage:
    return LoadedPage(SEARCH_URL, final_url, status, html, datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE))


@pytest.mark.parametrize(
    ("text", "query"),
    [
        ("Ryzen 5 7600", "Ryzen%205%207600"),
        ("  Ryzen   5\t7600 ", "Ryzen%205%207600"),
        ("Memória DDR5", "Mem%C3%B3ria%20DDR5"),
        ("cabo & fonte", "cabo%20%26%20fonte"),
        ("a+b=1/2?", "a%2Bb%3D1%2F2%3F"),
        ("0730143314442", "0730143314442"),
    ],
)
def test_the_search_address(text: str, query: str) -> None:
    assert search_url(ProductQuery(text)) == f"{SITE}/s?k={query}"


def test_products_come_in_page_order_and_once() -> None:
    # The page also links a sponsored click-through, a navigation, an aside, a footer, another shop and a category.
    asins = ["B0CXAMD760", *(f"B0CEXAMP0{number}" for number in range(2, 8))]

    assert parse_search_page(loaded(amazon_br_page("search_results"))) == Ok(
        tuple(f"{SITE}/dp/{asin}" for asin in asins)
    )


@pytest.mark.parametrize(
    "link",
    [
        '<a href="/sspa/click?url=%2Fdp%2FB0CSPONSR1">',
        '<a href="/dp/B0CSHORT1">',
        '<a href="/b/?node=1">',
        '<a href="https://www.example.com/dp/B0CEXAMP09">',
        '<a href="https://www.amazon.com.br@example.com/dp/B0CEXAMP09">',
        '<a href="https://[broken/dp/B0CEXAMP09">',
        "<a>",
    ],
)
def test_only_product_links_of_amazon_are_followed(link: str) -> None:
    html = f'<main>{link}a</a><a href="/dp/B0CEXAMP01">b</a></main>'

    assert parse_search_page(loaded(html)) == Ok((f"{SITE}/dp/B0CEXAMP01",))


def test_links_of_the_header_footer_navigation_and_aside_are_ignored() -> None:
    html = (
        '<header><a href="/dp/B0CEXAMP01">x</a></header><nav><a href="/dp/B0CEXAMP02">x</a></nav>'
        '<aside><a href="/dp/B0CEXAMP03">x</a></aside><footer><a href="/dp/B0CEXAMP04">x</a></footer>'
        '<main><a href="/gp/product/B0CEXAMP05">x</a></main>'
    )

    assert parse_search_page(loaded(html)) == Ok((f"{SITE}/dp/B0CEXAMP05",))


def test_no_results_is_an_empty_answer_in_spite_of_recommendations() -> None:
    assert parse_search_page(loaded(amazon_br_page("search_no_results"))) == Ok(())


@pytest.mark.parametrize(
    "page",
    [
        loaded(""),
        loaded("<main><h1>MARKER</h1><a href='/b/?node=1'>MARKER</a></main>"),
        loaded('<nav><a href="/dp/B0CEXAMP01">MARKER</a></nav>'),
        loaded(amazon_br_page("search_results"), final_url=f"{SITE}/"),
        loaded(amazon_br_page("search_results"), final_url=f"{SITE}/dp/B0CXAMD760"),
        loaded(amazon_br_page("search_results"), final_url=f"{SITE}/b?node=1"),
        loaded(amazon_br_page("search_no_results"), final_url=f"{SITE}/gp/cart"),
        loaded(amazon_br_page("search_results"), final_url="https://www.example.com/s?k=x"),
        loaded(amazon_br_page("search_results"), status=503),
        loaded(amazon_br_page("search_results"), status=404),
    ],
    ids=[
        "empty",
        "no product links",
        "menu only",
        "home page",
        "product page",
        "category",
        "cart",
        "another site",
        "error 503",
        "error 404",
    ],
)
def test_a_page_that_is_not_an_answer_is_unreadable(page: LoadedPage) -> None:
    result = parse_search_page(page)

    assert isinstance(result, Err)
    assert result.error.kind is FailureKind.UNREADABLE
    assert result.error.detail.startswith(f"{SEARCH_URL}: ")
    assert "MARKER" not in result.error.detail


def test_the_search_path_may_end_with_a_slash() -> None:
    assert isinstance(parse_search_page(loaded(amazon_br_page("search_results"), final_url=f"{SITE}/s/?k=x")), Ok)
