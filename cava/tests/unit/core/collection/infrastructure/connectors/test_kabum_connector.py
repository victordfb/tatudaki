import logging

import pytest

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.connector_health import ConnectorHealth
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.domain.shipping import BasketItem, Cep
from cava.core.collection.infrastructure.connectors.kabum.kabum_connector import KABUM, KabumConnector
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from tests.conftest import SavedPages, changed, kabum_page

SITE = "https://www.kabum.com.br"
QUERY = ProductQuery("Ryzen 5 7600")
SEARCH_URL = f"{SITE}/busca/ryzen-5-7600"
RYZEN = kabum_page("product_ryzen_5_7600")
RYZEN_URL = f"{SITE}/produto/520369/processador-amd-ryzen-5-7600"
PRODUCT_URLS = [RYZEN_URL, *(f"{SITE}/produto/30000{number}/processador-exemplo-{number}" for number in range(2, 8))]
READ_URLS = PRODUCT_URLS[:5]
TIMEOUT = ConnectorFailure(FailureKind.TIMEOUT, "slow page")
LISTING = Listing.first_seen(
    ObservedListing(
        source_id=KABUM.source_id,
        external_id="520369",
        seller=Seller("kabum", "KaBuM!"),
        url=RYZEN_URL,
        title="Ryzen 5 7600",
        condition=Condition.NEW,
        card_price=Money.of("1200.00"),
        pix_price=None,
        stock=None,
        seen_at=SavedPages().loaded_at,
    )
)


@pytest.fixture
def pages() -> SavedPages:
    """A search with 7 products, each with a good page."""
    pages = SavedPages()
    pages.serve(SEARCH_URL, kabum_page("search_results"))
    for url in PRODUCT_URLS:
        pages.serve(url, changed(RYZEN, '"code": 520369,', f'"code": {url.split("/")[4]},'))
    return pages


@pytest.fixture
def connector(pages: SavedPages) -> KabumConnector:
    return KabumConnector(pages)


def found_ids(connector: KabumConnector) -> list[str]:
    result = connector.search(QUERY)
    assert isinstance(result, Ok), result
    return [listing.external_id for listing in result.value]


def test_a_search_reads_the_pages_of_the_first_5_products(connector: KabumConnector, pages: SavedPages) -> None:
    result = connector.search(QUERY)

    assert isinstance(result, Ok)
    assert [listing.external_id for listing in result.value] == ["520369", "300002", "300003", "300004", "300005"]
    assert result.value[0].card_price == Money.of("1099.90")  # its own page's price, not the 900.90 of the results
    assert pages.reads == [SEARCH_URL, *READ_URLS]


def test_a_search_without_results_reads_no_product(connector: KabumConnector, pages: SavedPages) -> None:
    pages.serve(SEARCH_URL, kabum_page("search_no_results"))

    assert connector.search(QUERY) == Ok(())
    assert pages.reads == [SEARCH_URL]


def test_a_bad_product_page_is_skipped_and_logged(
    connector: KabumConnector, pages: SavedPages, caplog: pytest.LogCaptureFixture
) -> None:
    pages.serve(READ_URLS[1], "<p>MARKER</p>")

    with caplog.at_level(logging.WARNING):
        assert found_ids(connector) == ["520369", "300003", "300004", "300005"]

    [record] = caplog.records
    assert READ_URLS[1] in record.getMessage()
    assert "unreadable" in record.getMessage()
    assert "MARKER" not in caplog.text


@pytest.mark.parametrize(
    ("bad", "found", "reads"),
    [
        ((1, 2, 3), ["520369"], 4),  # three in a row: the fifth is not read
        ((0, 1, 3, 4), ["300003"], 5),
    ],
)
def test_three_bad_pages_in_a_row_stop_the_search(
    connector: KabumConnector, pages: SavedPages, bad: tuple[int, ...], found: list[str], reads: int
) -> None:
    for index in bad:
        pages.fail(READ_URLS[index], TIMEOUT)

    assert found_ids(connector) == found
    assert pages.reads == [SEARCH_URL, *READ_URLS[:reads]]


def test_only_bad_pages_fail_the_search_with_the_last_failure(connector: KabumConnector, pages: SavedPages) -> None:
    last = ConnectorFailure(FailureKind.UNREACHABLE, "the third")
    for url, failure in zip(READ_URLS, [TIMEOUT, TIMEOUT, last, TIMEOUT, TIMEOUT], strict=True):
        pages.fail(url, failure)

    assert connector.search(QUERY) == Err(last)
    assert pages.reads == [SEARCH_URL, *READ_URLS[:3]]


def test_gone_product_pages_are_skipped_without_counting_as_failures(
    connector: KabumConnector, pages: SavedPages
) -> None:
    for url in READ_URLS:
        pages.serve(url, "", status=404)
    assert connector.search(QUERY) == Ok(())

    pages.fail(READ_URLS[4], TIMEOUT)
    assert connector.search(QUERY) == Err(TIMEOUT)


def test_a_failure_of_the_results_page_is_passed_on(connector: KabumConnector, pages: SavedPages) -> None:
    refused = ConnectorFailure(FailureKind.DISALLOWED, "robots.txt does not allow it")
    pages.fail(SEARCH_URL, refused)

    assert connector.search(QUERY) == Err(refused)
    assert pages.reads == [SEARCH_URL]


def test_a_refresh_reads_the_page_of_the_listing(connector: KabumConnector, pages: SavedPages) -> None:
    result = connector.refresh(LISTING)

    assert isinstance(result, Ok)
    assert isinstance(result.value, ObservedListing)
    assert (result.value.key, result.value.card_price) == (LISTING.key, Money.of("1099.90"))
    assert pages.reads == [RYZEN_URL]


@pytest.mark.parametrize(
    ("page", "status"), [("product_not_found", 200), ("product_not_found", 404), ("product_not_found", 410)]
)
def test_a_refresh_finds_the_page_gone(connector: KabumConnector, pages: SavedPages, page: str, status: int) -> None:
    pages.serve(RYZEN_URL, kabum_page(page), status=status)

    assert connector.refresh(LISTING) == Ok(ListingGone())


@pytest.mark.parametrize("final_url", [f"{SITE}/", f"{SITE}/produto/300002/processador-exemplo-2"])
def test_a_refresh_led_elsewhere_is_unreadable(connector: KabumConnector, pages: SavedPages, final_url: str) -> None:
    pages.serve(RYZEN_URL, RYZEN, final_url=final_url)

    result = connector.refresh(LISTING)

    assert isinstance(result, Err)
    assert result.error.kind is FailureKind.UNREADABLE


@pytest.mark.parametrize("kind", list(FailureKind))
def test_a_failure_of_the_reader_is_passed_on_unchanged(
    connector: KabumConnector, pages: SavedPages, kind: FailureKind
) -> None:
    pages.fail(RYZEN_URL, ConnectorFailure(kind, "why"))

    assert connector.refresh(LISTING) == Err(ConnectorFailure(kind, "why"))


def test_shipping_quotes_are_refused_without_reading_a_page(connector: KabumConnector, pages: SavedPages) -> None:
    result = connector.shipping_quote((BasketItem(LISTING.key, 1),), Cep("01001000"))

    assert isinstance(result, Err)
    assert "not available yet" in result.error.detail
    assert pages.reads == []
    assert connector.health() is ConnectorHealth.HEALTHY


def test_health_follows_the_last_answer(connector: KabumConnector, pages: SavedPages) -> None:
    assert connector.health() is ConnectorHealth.HEALTHY

    pages.fail(RYZEN_URL, TIMEOUT)
    connector.refresh(LISTING)
    assert connector.health() is ConnectorHealth.FAILING

    pages.serve(RYZEN_URL, "", status=404)
    connector.refresh(LISTING)
    assert connector.health() is ConnectorHealth.HEALTHY

    pages.fail(SEARCH_URL, TIMEOUT)
    connector.search(QUERY)
    assert connector.health() is ConnectorHealth.FAILING

    pages.serve(SEARCH_URL, kabum_page("search_no_results"))
    connector.search(QUERY)
    assert connector.health() is ConnectorHealth.HEALTHY
