from datetime import datetime

import pytest

from cava.core.collection.domain.connector_failure import FailureKind
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.magazine_luiza.magazine_luiza_search_page import (
    parse_search_page,
    search_url,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.result import Err, Ok
from tests.conftest import magazine_luiza_page

SITE = "https://www.magazineluiza.com.br"
SEARCH_URL = f"{SITE}/busca/Ryzen+5+7600/"


def loaded(html: str, *, final_url: str = SEARCH_URL, status: int = 200) -> LoadedPage:
    return LoadedPage(SEARCH_URL, final_url, status, html, datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE))


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("Ryzen 5  7600", "Ryzen+5+7600"),
        ("  Ryzen   5\t7600 ", "Ryzen+5+7600"),
        ("Memória DDR5", "Mem%C3%B3ria+DDR5"),
        ("cabo & fonte", "cabo+%26+fonte"),
        ("a/b 100%", "a%2Fb+100%25"),
        ("a+b=1?", "a%2Bb%3D1%3F"),
        ("0730143314442", "0730143314442"),
    ],
)
def test_the_search_address(text: str, words: str) -> None:
    assert search_url(ProductQuery(text)) == f"{SITE}/busca/{words}/"


def test_products_come_in_page_order_and_once() -> None:
    # The page also links a header, an aside and a footer product, a sponsored click-through, a seller, another site.
    codes = ["ghe0ba2bj1", "kc5de7e3gb", "238980500", "0217201", "hb6jkc4ef2", "hb6jkc4ef3", "hb6jkc4ef4"]

    assert parse_search_page(loaded(magazine_luiza_page("search_results"))) == Ok(
        tuple(f"{SITE}/p/{code}/" for code in codes)
    )


@pytest.mark.parametrize(
    "link",
    [
        '<a href="/click/patrocinado/?destino=%2Fp%2Fab12cd34e9%2F">',
        '<a href="/p/abc/">',
        '<a href="/lojista/loja-exemplo/">',
        '<a href="/busca/ryzen/">',
        '<a href="https://www.example.com/p/ab12cd34e9/">',
        '<a href="https://www.magazineluiza.com.br@example.com/p/ab12cd34e9/">',
        '<a href="https://[broken/p/ab12cd34e9/">',
        "<a>",
    ],
)
def test_only_product_links_of_magazine_luiza_are_followed(link: str) -> None:
    html = f'<main>{link}a</a><a href="/p/ab12cd34e1/">b</a></main>'

    assert parse_search_page(loaded(html)) == Ok((f"{SITE}/p/ab12cd34e1/",))


def test_links_of_the_header_footer_navigation_and_aside_are_ignored() -> None:
    html = (
        '<header><a href="/p/ab12cd34e1/">x</a></header><nav><a href="/p/ab12cd34e2/">x</a></nav>'
        '<aside><a href="/p/ab12cd34e3/">x</a></aside><footer><a href="/p/ab12cd34e4/">x</a></footer>'
        '<main><a href="/slug/p/ab12cd34e5/in/x/">x</a></main>'
    )

    assert parse_search_page(loaded(html)) == Ok((f"{SITE}/p/ab12cd34e5/",))


def test_a_product_linked_twice_with_different_queries_is_one_product() -> None:
    html = '<main><a href="/p/ab12cd34e1/?a=1">x</a><a href="/s/p/ab12cd34e1/#r">y</a></main>'

    assert parse_search_page(loaded(html)) == Ok((f"{SITE}/p/ab12cd34e1/",))


def test_no_results_is_an_empty_answer_in_spite_of_recommendations() -> None:
    assert parse_search_page(loaded(magazine_luiza_page("search_no_results"))) == Ok(())


@pytest.mark.parametrize(
    "message",
    ["Nenhum resultado para &quot;zzzz&quot;", "Não encontramos resultados para zzzz", "NENHUM RESULTADO PARA x"],
)
def test_the_no_results_messages(message: str) -> None:
    html = f'<main><h1>{message}</h1><a href="/p/ab12cd34e1/">recomendado</a></main>'

    assert parse_search_page(loaded(html)) == Ok(())


@pytest.mark.parametrize(
    "page",
    [
        loaded(""),
        loaded("<main><h1>MARKER</h1><a href='/lojista/loja-exemplo/'>MARKER</a></main>"),
        loaded('<nav><a href="/p/ab12cd34e1/">MARKER</a></nav>'),
        loaded(magazine_luiza_page("search_results"), final_url=f"{SITE}/"),
        loaded(magazine_luiza_page("search_results"), final_url=f"{SITE}/p/ghe0ba2bj1/"),
        loaded(magazine_luiza_page("search_results"), final_url=f"{SITE}/sacola/"),
        loaded(magazine_luiza_page("search_results"), final_url=f"{SITE}/busca/"),
        loaded(magazine_luiza_page("search_no_results"), final_url=f"{SITE}/lojista/loja-exemplo/"),
        loaded(magazine_luiza_page("search_results"), final_url="https://www.example.com/busca/x/"),
        loaded(magazine_luiza_page("search_results"), status=500),
        loaded(magazine_luiza_page("search_results"), status=404),
    ],
    ids=[
        "empty",
        "no product links",
        "menu only",
        "home page",
        "product page",
        "bag",
        "search without words",
        "seller page",
        "another site",
        "error 500",
        "error 404",
    ],
)
def test_a_page_that_is_not_an_answer_is_unreadable(page: LoadedPage) -> None:
    result = parse_search_page(page)

    assert isinstance(result, Err)
    assert result.error.kind is FailureKind.UNREADABLE
    assert result.error.detail.startswith(f"{SEARCH_URL}: ")
    assert "MARKER" not in result.error.detail


def test_the_search_path_may_end_without_a_slash() -> None:
    page = loaded(magazine_luiza_page("search_results"), final_url=f"{SITE}/busca/ryzen+5+7600")

    assert isinstance(parse_search_page(page), Ok)


def test_the_search_may_have_a_query_string() -> None:
    page = loaded(magazine_luiza_page("search_results"), final_url=f"{SITE}/busca/ryzen/?page=2")

    assert isinstance(parse_search_page(page), Ok)
