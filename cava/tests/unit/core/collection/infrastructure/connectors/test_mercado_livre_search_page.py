from datetime import datetime

import pytest

from cava.core.collection.domain.connector_failure import FailureKind
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_search_page import (
    parse_search_page,
    search_url,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.result import Err, Ok
from tests.conftest import mercado_livre_page

SEARCH = "https://lista.mercadolivre.com.br"
SEARCH_URL = f"{SEARCH}/ryzen-5-7600"
SITE = "https://www.mercadolivre.com.br"
ITEMS = "https://produto.mercadolivre.com.br"
RESULTS = mercado_livre_page("search_results")
NO_RESULTS = mercado_livre_page("search_no_results")
GOOD = f"{SITE}/p/MLB2"


def loaded(html: str, *, final_url: str = SEARCH_URL, status: int = 200) -> LoadedPage:
    return LoadedPage(SEARCH_URL, final_url, status, html, datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE))


@pytest.mark.parametrize(
    ("text", "path"),
    [
        ("Ryzen 5 7600", "ryzen-5-7600"),
        ("  Ryzen   5\t7600 ", "ryzen-5-7600"),
        ("Memória DDR5", "mem%C3%B3ria-ddr5"),
        ("cabo & fonte 1/2?", "cabo-%26-fonte-1%2F2%3F"),
        ("#1 100%", "%231-100%25"),
    ],
)
def test_the_search_address(text: str, path: str) -> None:
    assert search_url(ProductQuery(text)) == f"{SEARCH}/{path}"


def test_both_kinds_of_result_come_in_page_order_once_and_clean() -> None:
    assert parse_search_page(loaded(RESULTS)) == Ok(
        (
            f"{SITE}/processador-amd-ryzen-5-7600/p/MLB21621",
            f"{ITEMS}/MLB-4300000001-processador-amd-ryzen-5-5600-am4-_JM",
            f"{SITE}/processador-exemplo-3/p/MLB300003",
            f"{ITEMS}/MLB-300004-processador-exemplo-4-_JM",
            f"{SITE}/p/MLB300005",
            f"{SITE}/processador-exemplo-6/p/MLB300006",
            f"{ITEMS}/MLB-300007-processador-exemplo-7-_JM",
        )
    )


def test_a_catalog_product_and_an_item_with_the_same_number_are_two_results() -> None:
    html = f'<a href="{SITE}/p/MLB7">a</a><a href="{ITEMS}/MLB-7-x-_JM">b</a><a href="{SITE}/novo/p/MLB7">c</a>'

    assert parse_search_page(loaded(html)) == Ok((f"{SITE}/p/MLB7", f"{ITEMS}/MLB-7-x-_JM"))


@pytest.mark.parametrize(
    "href",
    [
        "https://click1.mercadolivre.com.br/mclics/clicks/external/MLB/count?a=x",
        f"{SITE}/variacoes/up/MLBU900005",
        f"{SEARCH}/informatica/processadores",
        f"{SITE}/p/MLB1/s",
        "https://www.example.com/p/MLB1",
        "https://www.mercadolivre.com.br.example.com/p/MLB1",
        "https://www.mercadolivre.com.br@example.com/p/MLB1",
        "https://produto.mercadolivre.com.ar/MLB-1-x-_JM",
        f"{SITE}/MLB-1-x-_JM",
        f"{ITEMS}/p/MLB1",
        "/p/MLB1",  # relative to the search host, which has no products
        "http://www.mercadolivre.com.br/p/MLB1",
        "https://[broken/p/MLB1",
        "javascript:void(0)",
    ],
)
def test_other_links_are_not_followed(href: str) -> None:
    html = f'<main><a href="{href}">a</a><a href="{GOOD}">b</a></main>'

    assert parse_search_page(loaded(html)) == Ok((GOOD,))


@pytest.mark.parametrize("tag", ["header", "footer", "nav", "aside"])
def test_links_outside_the_results_are_not_followed(tag: str) -> None:
    html = f'<main><{tag}><a href="{SITE}/p/MLB1">a</a></{tag}><a href="{GOOD}">b</a></main>'

    assert parse_search_page(loaded(html)) == Ok((GOOD,))


@pytest.mark.parametrize(
    "html",
    [
        NO_RESULTS,
        NO_RESULTS.replace("Não há anúncios que correspondem à sua busca", "Nenhum resultado encontrado"),
        NO_RESULTS.replace("Não há anúncios que correspondem à sua busca", "Não encontramos produtos"),
    ],
)
@pytest.mark.parametrize("status", [200, 404])
def test_no_results_is_an_empty_answer_in_spite_of_recommendations(html: str, status: int) -> None:
    assert parse_search_page(loaded(html, status=status)) == Ok(())


def test_a_search_may_be_led_to_a_category() -> None:
    page = loaded(f'<a href="{GOOD}">b</a>', final_url=f"{SEARCH}/informatica/processadores/ryzen-5-7600")

    assert parse_search_page(page) == Ok((GOOD,))


@pytest.mark.parametrize(
    "page",
    [
        loaded(""),
        loaded("<main><h1>MARKER</h1></main>"),
        loaded(mercado_livre_page("verification")),
        loaded(RESULTS, final_url=f"{SITE}/"),
        loaded(RESULTS, final_url=f"{SITE}/gz/account-verification?go=x"),
        loaded(NO_RESULTS, final_url=f"{SITE}/ofertas"),
        loaded(RESULTS, final_url="https://www.example.com/ryzen-5-7600"),
        loaded(RESULTS, status=404),
    ],
    ids=["empty", "no links", "verification", "home", "login", "no results elsewhere", "another site", "error status"],
)
def test_a_page_that_is_not_an_answer_is_unreadable(page: LoadedPage) -> None:
    result = parse_search_page(page)

    assert isinstance(result, Err)
    assert result.error.kind is FailureKind.UNREADABLE
    assert result.error.detail.startswith(f"{SEARCH_URL}: ")
    assert "MARKER" not in result.error.detail
