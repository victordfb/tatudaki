from datetime import datetime

import pytest

from cava.core.collection.domain.connector_failure import FailureKind
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.terabyte.terabyte_search_page import parse_search_page, search_url
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.result import Err, Ok
from tests.conftest import terabyte_page

SITE = "https://www.terabyteshop.com.br"
SEARCH_URL = f"{SITE}/busca?str=Ryzen%205%207600"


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
    assert search_url(ProductQuery(text)) == f"{SITE}/busca?str={query}"


def test_products_come_in_page_order_and_once() -> None:
    # The page also links the menu, categories, a sponsored product, another shop and the next page.
    expected = [f"{SITE}/produto/21621/processador-amd-ryzen-5-7600"]
    expected += [f"{SITE}/produto/30000{number}/processador-exemplo-{number}" for number in range(2, 8)]

    assert parse_search_page(loaded(terabyte_page("search_results"))) == Ok(tuple(expected))


@pytest.mark.parametrize(
    "link",
    [
        '<a href="/hardware/processadores">',
        '<a href="/">',
        "<a>",
        '<a href="/produto/processador">',
        '<a href="/produto/1/x/avaliacoes">',
        '<a href="https://www.example.com/produto/1/x">',
        '<a href="//www.example.com/produto/1/x">',
        '<a href="https://www.terabyteshop.com.br.example.com/produto/1/x">',
        '<a href="https://www.terabyteshop.com.br@example.com/produto/1/x">',
        '<a href="https://blog.terabyteshop.com.br/produto/1/x">',
        '<a href="javascript:void(0)">',
        '<a href="https://[broken/produto/1/x">',
        '<a href="/produto/1/x\ud83d">',  # half an emoji: the address could be neither read nor stored
    ],
)
def test_only_product_links_of_terabyte_are_followed(link: str) -> None:
    html = f'<main>{link}a</a><a href="/produto/2/y">b</a></main>'

    assert parse_search_page(loaded(html)) == Ok((f"{SITE}/produto/2/y",))


@pytest.mark.parametrize("tag", ["header", "footer", "nav", "aside"])
def test_links_outside_the_results_are_not_followed(tag: str) -> None:
    html = f'<main><{tag}><a href="/produto/1/x">a</a></{tag}><a href="/produto/2/y">b</a></main>'

    assert parse_search_page(loaded(html)) == Ok((f"{SITE}/produto/2/y",))


def test_the_same_product_at_two_addresses_counts_once() -> None:
    html = '<a href="/produto/1/x?origem=a#b">a</a><a href="/produto/2/y">b</a><a href="/produto/1/novo-nome">c</a>'

    assert parse_search_page(loaded(html)) == Ok((f"{SITE}/produto/1/x", f"{SITE}/produto/2/y"))


def test_no_results_is_an_empty_answer_in_spite_of_recommendations() -> None:
    assert parse_search_page(loaded(terabyte_page("search_no_results"))) == Ok(())


@pytest.mark.parametrize(
    "page",
    [
        loaded(""),
        loaded("<main><h1>MARKER</h1><a href='/hardware'>MARKER</a></main>"),
        loaded('<nav><a href="/produto/1/x">MARKER</a></nav>'),
        loaded(terabyte_page("search_results"), final_url=f"{SITE}/"),
        loaded(terabyte_page("search_results"), final_url=f"{SITE}/produto/21621/processador-amd-ryzen-5-7600"),
        loaded(terabyte_page("search_no_results"), final_url=f"{SITE}/hardware/processadores"),
        loaded(terabyte_page("search_results"), final_url=f"{SITE}/buscador?str=x"),
        loaded(terabyte_page("search_results"), final_url="https://www.example.com/busca?str=x"),
        loaded(terabyte_page("search_results"), status=404),
    ],
    ids=[
        "empty",
        "category links",
        "menu only",
        "home page",
        "product page",
        "category without results",
        "path that only starts alike",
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
