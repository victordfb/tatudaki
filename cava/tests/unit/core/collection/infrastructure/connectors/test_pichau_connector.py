import logging

import pytest

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.connector_health import ConnectorHealth
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.domain.shipping import BasketItem, Cep
from cava.core.collection.infrastructure.connectors.pichau.pichau_connector import PICHAU, PichauConnector
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from tests.conftest import SavedPages, changed, pichau_page

SITE = "https://www.pichau.com.br"
QUERY = ProductQuery("Ryzen 5 7600")
SEARCH_URL = f"{SITE}/search?q=Ryzen%205%207600"
RYZEN = pichau_page("product_ryzen_5_7600")
RYZEN_SLUG = "processador-amd-ryzen-5-7600"
RYZEN_URL = f"{SITE}/{RYZEN_SLUG}"
SLUGS = [RYZEN_SLUG, *(f"processador-exemplo-{number}" for number in range(2, 8))]
READ_URLS = [f"{SITE}/{slug}" for slug in SLUGS[:5]]
TIMEOUT = ConnectorFailure(FailureKind.TIMEOUT, "slow page")
LISTING = Listing.first_seen(
    ObservedListing(
        source_id=PICHAU.source_id,
        external_id=f"SKU-{RYZEN_SLUG}",
        seller=Seller("pichau", "Pichau"),
        url=RYZEN_URL,
        title="Ryzen 5 7600",
        condition=Condition.NEW,
        card_price=Money.of("1200.00"),
        pix_price=None,
        stock=None,
        seen_at=SavedPages().loaded_at,
    )
)


def product_page(slug: str) -> str:
    html = changed(RYZEN, '"sku": "PCH-RYZEN-7600",', f'"sku": "SKU-{slug}",')
    return changed(html, f'"url_key": "{RYZEN_SLUG}",', f'"url_key": "{slug}",')


@pytest.fixture
def pages() -> SavedPages:
    """A search with 7 products, each with a good page."""
    pages = SavedPages()
    pages.serve(SEARCH_URL, pichau_page("search_results"))
    for slug in SLUGS:
        pages.serve(f"{SITE}/{slug}", product_page(slug))
    return pages


@pytest.fixture
def connector(pages: SavedPages) -> PichauConnector:
    return PichauConnector(pages)


def found_ids(connector: PichauConnector) -> list[str]:
    result = connector.search(QUERY)
    assert isinstance(result, Ok), result
    return [listing.external_id for listing in result.value]


def test_a_search_reads_the_pages_of_the_first_5_products(connector: PichauConnector, pages: SavedPages) -> None:
    assert found_ids(connector) == [f"SKU-{slug}" for slug in SLUGS[:5]]
    assert pages.reads == [SEARCH_URL, *READ_URLS]


def test_a_search_without_results_reads_no_product(connector: PichauConnector, pages: SavedPages) -> None:
    pages.serve(SEARCH_URL, pichau_page("search_no_results"))

    assert connector.search(QUERY) == Ok(())
    assert pages.reads == [SEARCH_URL]


def test_a_bad_product_page_is_skipped_and_logged(
    connector: PichauConnector, pages: SavedPages, caplog: pytest.LogCaptureFixture
) -> None:
    pages.serve(READ_URLS[1], "<p>MARKER</p>")

    with caplog.at_level(logging.WARNING):
        assert found_ids(connector) == [f"SKU-{slug}" for slug in SLUGS[:5] if slug != SLUGS[1]]

    [record] = caplog.records
    assert READ_URLS[1] in record.getMessage()
    assert "MARKER" not in caplog.text


def test_three_bad_pages_in_a_row_stop_the_search(connector: PichauConnector, pages: SavedPages) -> None:
    for url in READ_URLS[1:4]:
        pages.fail(url, TIMEOUT)

    assert found_ids(connector) == [f"SKU-{RYZEN_SLUG}"]
    assert pages.reads == [SEARCH_URL, *READ_URLS[:4]]


def test_only_bad_pages_fail_the_search_with_the_last_failure(connector: PichauConnector, pages: SavedPages) -> None:
    last = ConnectorFailure(FailureKind.UNREACHABLE, "the third")
    for url, failure in zip(READ_URLS[:3], [TIMEOUT, TIMEOUT, last], strict=True):
        pages.fail(url, failure)

    assert connector.search(QUERY) == Err(last)


def test_a_failure_of_the_results_page_is_passed_on(connector: PichauConnector, pages: SavedPages) -> None:
    refused = ConnectorFailure(FailureKind.DISALLOWED, "robots.txt does not allow it")
    pages.fail(SEARCH_URL, refused)

    assert connector.search(QUERY) == Err(refused)
    assert pages.reads == [SEARCH_URL]


def test_a_refresh_reads_the_page_of_the_listing(connector: PichauConnector, pages: SavedPages) -> None:
    result = connector.refresh(LISTING)

    assert isinstance(result, Ok)
    assert isinstance(result.value, ObservedListing)
    assert (result.value.key, result.value.card_price) == (LISTING.key, Money.of("1176.35"))
    assert pages.reads == [RYZEN_URL]


@pytest.mark.parametrize("status", [200, 404, 410])
def test_a_refresh_finds_the_page_gone(connector: PichauConnector, pages: SavedPages, status: int) -> None:
    pages.serve(RYZEN_URL, pichau_page("product_not_found"), status=status)

    assert connector.refresh(LISTING) == Ok(ListingGone())


@pytest.mark.parametrize("path", ["/", "/processadores"])
def test_a_refresh_led_elsewhere_is_unreadable(connector: PichauConnector, pages: SavedPages, path: str) -> None:
    pages.serve(RYZEN_URL, pichau_page("product_not_found"), final_url=SITE + path)

    result = connector.refresh(LISTING)

    assert isinstance(result, Err)
    assert result.error.kind is FailureKind.UNREADABLE


@pytest.mark.parametrize("kind", list(FailureKind))
def test_a_failure_of_the_reader_is_passed_on_unchanged(
    connector: PichauConnector, pages: SavedPages, kind: FailureKind
) -> None:
    pages.fail(RYZEN_URL, ConnectorFailure(kind, "why"))

    assert connector.refresh(LISTING) == Err(ConnectorFailure(kind, "why"))


def test_shipping_quotes_are_refused_without_reading_a_page(connector: PichauConnector, pages: SavedPages) -> None:
    result = connector.shipping_quote((BasketItem(LISTING.key, 1),), Cep("01001000"))

    assert isinstance(result, Err)
    assert result.error.detail == "Pichau shipping quotes are not available yet"
    assert pages.reads == []
    assert connector.health() is ConnectorHealth.HEALTHY


def test_health_follows_the_last_answer(connector: PichauConnector, pages: SavedPages) -> None:
    assert connector.health() is ConnectorHealth.HEALTHY

    pages.fail(RYZEN_URL, TIMEOUT)
    connector.refresh(LISTING)
    assert connector.health() is ConnectorHealth.FAILING

    connector.search(QUERY)  # the other products are still read
    assert connector.health() is ConnectorHealth.HEALTHY
