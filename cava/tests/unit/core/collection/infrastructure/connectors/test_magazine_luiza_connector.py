import logging

import pytest

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.domain.shipping import BasketItem, Cep, ShippingQuote
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.browser.calculator_script import OpenPage
from cava.core.collection.infrastructure.connectors.magazine_luiza.magazine_luiza_connector import (
    MAGAZINE_LUIZA,
    MagazineLuizaConnector,
)
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from tests.conftest import SavedPages, magazine_luiza_page

SITE = "https://www.magazineluiza.com.br"
QUERY = ProductQuery("Ryzen 5 7600")
SEARCH_URL = f"{SITE}/busca/Ryzen+5+7600/"
RYZEN = magazine_luiza_page("product_ryzen_5_7600")
RYZEN_CODE = "ghe0ba2bj1"
RYZEN_URL = f"{SITE}/p/{RYZEN_CODE}/"
CODES = [RYZEN_CODE, "kc5de7e3gb", "238980500", "0217201", "hb6jkc4ef2", "hb6jkc4ef3", "hb6jkc4ef4"]
READ_URLS = [f"{SITE}/p/{code}/" for code in CODES[:5]]
TIMEOUT = ConnectorFailure(FailureKind.TIMEOUT, "slow page")
MAGALU = Seller("magazine-luiza", "Magazine Luiza")
LOJA = Seller("loja-exemplo", "Loja Exemplo")


def listing_with(seller: Seller) -> Listing:
    return Listing.first_seen(
        ObservedListing(
            source_id=MAGAZINE_LUIZA.source_id,
            external_id=RYZEN_CODE,
            seller=seller,
            url=RYZEN_URL,
            title="Ryzen 5 7600",
            condition=Condition.NEW,
            card_price=Money.of("1200.00"),
            pix_price=None,
            stock=None,
            seen_at=SavedPages().loaded_at,
        )
    )


LISTING = listing_with(MAGALU)


@pytest.fixture
def pages() -> SavedPages:
    """A search with 7 products, each with a good page."""
    pages = SavedPages()
    pages.serve(SEARCH_URL, magazine_luiza_page("search_results"))
    for code in CODES:
        pages.serve(f"{SITE}/p/{code}/", RYZEN)
    return pages


@pytest.fixture
def connector(pages: SavedPages) -> MagazineLuizaConnector:
    return MagazineLuizaConnector(pages)


def found_ids(connector: MagazineLuizaConnector) -> list[str]:
    result = connector.search(QUERY)
    assert isinstance(result, Ok), result
    return [listing.external_id for listing in result.value]


def test_the_source_is_magazine_luiza() -> None:
    assert Source(SourceId("magazine-luiza"), "Magazine Luiza") == MAGAZINE_LUIZA


def test_a_search_reads_the_pages_of_the_first_5_products(connector: MagazineLuizaConnector, pages: SavedPages) -> None:
    assert found_ids(connector) == CODES[:5]
    assert pages.reads == [SEARCH_URL, *READ_URLS]


def test_a_search_gives_listings_of_magazine_luiza_with_prices(connector: MagazineLuizaConnector) -> None:
    result = connector.search(QUERY)

    assert isinstance(result, Ok)
    first = result.value[0]
    assert (first.card_price, first.pix_price, first.seller) == (Money.of("1176.35"), Money.of("999.90"), MAGALU)
    assert first.source_id == MAGAZINE_LUIZA.source_id


def test_a_search_without_results_reads_no_product(connector: MagazineLuizaConnector, pages: SavedPages) -> None:
    pages.serve(SEARCH_URL, magazine_luiza_page("search_no_results"))

    assert connector.search(QUERY) == Ok(())
    assert pages.reads == [SEARCH_URL]


def test_a_bad_product_page_is_skipped_and_logged(
    connector: MagazineLuizaConnector, pages: SavedPages, caplog: pytest.LogCaptureFixture
) -> None:
    pages.serve(READ_URLS[1], "<p>MARKER</p>")

    with caplog.at_level(logging.WARNING):
        assert found_ids(connector) == [code for code in CODES[:5] if code != CODES[1]]

    [record] = caplog.records
    assert READ_URLS[1] in record.getMessage()
    assert "MARKER" not in caplog.text


def test_an_unreadable_product_is_a_failed_read_and_never_a_guessed_price(
    connector: MagazineLuizaConnector, pages: SavedPages
) -> None:
    pages.serve(READ_URLS[0], magazine_luiza_page("product_member_only"))

    assert found_ids(connector) == CODES[1:5]


def test_three_bad_pages_in_a_row_stop_the_search(connector: MagazineLuizaConnector, pages: SavedPages) -> None:
    for url in READ_URLS[1:4]:
        pages.fail(url, TIMEOUT)

    assert found_ids(connector) == [RYZEN_CODE]
    assert pages.reads == [SEARCH_URL, *READ_URLS[:4]]


def test_only_bad_pages_fail_the_search_with_the_last_failure(
    connector: MagazineLuizaConnector, pages: SavedPages
) -> None:
    last = ConnectorFailure(FailureKind.UNREACHABLE, "the third")
    for url, failure in zip(READ_URLS[:3], [TIMEOUT, TIMEOUT, last], strict=True):
        pages.fail(url, failure)

    assert connector.search(QUERY) == Err(last)


def test_a_failure_of_the_results_page_is_passed_on(connector: MagazineLuizaConnector, pages: SavedPages) -> None:
    refused = ConnectorFailure(FailureKind.DISALLOWED, "robots.txt does not allow it")
    pages.fail(SEARCH_URL, refused)

    assert connector.search(QUERY) == Err(refused)
    assert pages.reads == [SEARCH_URL]


def test_a_human_check_at_the_results_page_opens_no_product(
    connector: MagazineLuizaConnector, pages: SavedPages
) -> None:
    check = ConnectorFailure(FailureKind.HUMAN_CHECK, "asked for a human check")
    pages.fail(SEARCH_URL, check)

    assert connector.search(QUERY) == Err(check)
    assert pages.reads == [SEARCH_URL]


def test_a_human_check_at_a_product_page_ends_the_search_at_once(
    connector: MagazineLuizaConnector, pages: SavedPages
) -> None:
    check = ConnectorFailure(FailureKind.HUMAN_CHECK, "asked for a human check")
    pages.fail(READ_URLS[1], check)

    assert connector.search(QUERY) == Err(check)
    assert pages.reads == [SEARCH_URL, *READ_URLS[:2]]


def test_a_search_that_led_to_the_saved_check_page_is_unreadable_not_empty(
    connector: MagazineLuizaConnector, pages: SavedPages
) -> None:
    pages.serve(SEARCH_URL, magazine_luiza_page("captcha"), final_url=f"{SITE}/challenge/validar")

    result = connector.search(QUERY)

    assert isinstance(result, Err)
    assert result.error.kind in (FailureKind.UNREADABLE, FailureKind.HUMAN_CHECK)
    assert pages.reads == [SEARCH_URL]


def test_the_saved_check_page_at_the_search_address_never_gives_an_empty_answer(
    connector: MagazineLuizaConnector, pages: SavedPages
) -> None:
    pages.serve(SEARCH_URL, magazine_luiza_page("captcha"))

    assert isinstance(connector.search(QUERY), Err)
    assert pages.reads == [SEARCH_URL]


def test_a_third_party_page_in_a_search_is_its_own_listing(
    connector: MagazineLuizaConnector, pages: SavedPages
) -> None:
    pages.serve(READ_URLS[0], magazine_luiza_page("product_third_party"))

    result = connector.search(QUERY)

    assert isinstance(result, Ok)
    assert result.value[0].seller == LOJA
    assert result.value[0].external_id == RYZEN_CODE
    assert result.value[0].key != result.value[1].key


def test_a_refresh_reads_the_page_of_the_listing(connector: MagazineLuizaConnector, pages: SavedPages) -> None:
    result = connector.refresh(LISTING)

    assert isinstance(result, Ok)
    assert isinstance(result.value, ObservedListing)
    assert (result.value.key, result.value.card_price) == (LISTING.key, Money.of("1176.35"))
    assert pages.reads == [RYZEN_URL]


@pytest.mark.parametrize("status", [200, 404, 410])
def test_a_refresh_finds_the_page_gone(connector: MagazineLuizaConnector, pages: SavedPages, status: int) -> None:
    pages.serve(RYZEN_URL, magazine_luiza_page("product_not_found"), status=status)

    assert connector.refresh(LISTING) == Ok(ListingGone())


@pytest.mark.parametrize("path", ["/", "/busca/ryzen/", "/p/kc5de7e3gb/"])
def test_a_refresh_led_elsewhere_is_unreadable(connector: MagazineLuizaConnector, pages: SavedPages, path: str) -> None:
    pages.serve(RYZEN_URL, magazine_luiza_page("product_not_found"), final_url=SITE + path)

    result = connector.refresh(LISTING)

    assert isinstance(result, Err)
    assert result.error.kind is FailureKind.UNREADABLE


def test_a_refresh_of_a_sold_out_page_with_no_seller_keeps_the_seller_of_the_listing(
    connector: MagazineLuizaConnector, pages: SavedPages
) -> None:
    pages.serve(RYZEN_URL, magazine_luiza_page("product_sold_out_no_seller"))
    listing = listing_with(LOJA)

    result = connector.refresh(listing)

    assert isinstance(result, Ok)
    assert isinstance(result.value, ObservedListing)
    assert (result.value.key, result.value.stock, result.value.card_price) == (listing.key, 0, None)


def test_the_same_sold_out_page_without_a_known_listing_is_unreadable_in_a_search(
    connector: MagazineLuizaConnector, pages: SavedPages
) -> None:
    pages.serve(READ_URLS[0], magazine_luiza_page("product_sold_out_no_seller"))

    assert found_ids(connector) == CODES[1:5]


def test_a_refresh_of_an_available_page_with_no_seller_is_unreadable_even_for_a_known_seller(
    connector: MagazineLuizaConnector, pages: SavedPages
) -> None:
    pages.serve(RYZEN_URL, magazine_luiza_page("product_no_seller"))

    result = connector.refresh(listing_with(LOJA))

    assert isinstance(result, Err)
    assert result.error.kind is FailureKind.UNREADABLE


def test_a_refresh_of_a_page_that_now_shows_another_seller_gives_the_other_sellers_listing(
    connector: MagazineLuizaConnector, pages: SavedPages
) -> None:
    pages.serve(RYZEN_URL, magazine_luiza_page("product_third_party"))

    result = connector.refresh(LISTING)

    assert isinstance(result, Ok)
    assert isinstance(result.value, ObservedListing)
    assert result.value.key != LISTING.key
    assert result.value.seller == LOJA


@pytest.mark.parametrize("kind", list(FailureKind))
def test_a_failure_of_the_reader_is_passed_on_unchanged(
    connector: MagazineLuizaConnector, pages: SavedPages, kind: FailureKind
) -> None:
    pages.fail(RYZEN_URL, ConnectorFailure(kind, "why"))

    assert connector.refresh(LISTING) == Err(ConnectorFailure(kind, "why"))


def test_a_shipping_quote_runs_the_calculator_script_and_reads_no_other_page(pages: SavedPages) -> None:
    pages.serve_script(magazine_luiza_page("shipping_quote"))
    connector = MagazineLuizaConnector(pages)

    result = connector.shipping_quote((BasketItem(LISTING.key, 2, RYZEN_URL),), Cep("70000001"))

    assert result == Ok(ShippingQuote(Money.of("39.90"), 4))
    assert pages.reads == []
    (script,) = pages.scripts
    assert script.steps[0] == OpenPage(RYZEN_URL)
