"""What every source built on `ProductPagesConnector` shares."""

import pytest

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.product_pages_connector import ProductPagesConnector, SourcePages
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result
from tests.conftest import SavedPages

SITE = "https://shop.example"
SEARCH_URL = f"{SITE}/search"
PRODUCT_URLS = tuple(f"{SITE}/{number}" for number in range(1, 6))
HUMAN_CHECK = ConnectorFailure(FailureKind.HUMAN_CHECK, "asked for a human check")
TIMEOUT = ConnectorFailure(FailureKind.TIMEOUT, "slow page")


def product_on(page: LoadedPage) -> Result[ObservedListing | ListingGone, ConnectorFailure]:
    seller, price = Seller("shop", "Shop"), Money.of("10.00")
    url = page.requested_url
    return Ok(
        ObservedListing(SourceId("shop"), url[-1], seller, url, "Fan", Condition.NEW, price, None, None, page.loaded_at)
    )


@pytest.fixture
def pages() -> SavedPages:
    pages = SavedPages()
    for url in (SEARCH_URL, *PRODUCT_URLS):
        pages.serve(url, "")
    return pages


@pytest.fixture
def connector(pages: SavedPages) -> ProductPagesConnector:
    return ProductPagesConnector(
        pages, SourcePages("Shop", lambda _: SEARCH_URL, lambda _: Ok(PRODUCT_URLS), product_on)
    )


@pytest.mark.parametrize("position", range(5))
def test_a_human_check_at_any_result_ends_the_search_at_once(
    position: int, connector: ProductPagesConnector, pages: SavedPages
) -> None:
    pages.fail(PRODUCT_URLS[position], HUMAN_CHECK)

    assert connector.search(ProductQuery("fan")) == Err(HUMAN_CHECK)
    assert pages.reads == [SEARCH_URL, *PRODUCT_URLS[: position + 1]]


def test_a_human_check_after_other_failures_is_the_one_reported(
    connector: ProductPagesConnector, pages: SavedPages
) -> None:
    pages.fail(PRODUCT_URLS[0], TIMEOUT)
    pages.fail(PRODUCT_URLS[2], HUMAN_CHECK)

    assert connector.search(ProductQuery("fan")) == Err(HUMAN_CHECK)
    assert pages.reads == [SEARCH_URL, *PRODUCT_URLS[:3]]


def test_a_human_check_at_the_results_page_opens_no_product(
    connector: ProductPagesConnector, pages: SavedPages
) -> None:
    pages.fail(SEARCH_URL, HUMAN_CHECK)

    assert connector.search(ProductQuery("fan")) == Err(HUMAN_CHECK)
    assert pages.reads == [SEARCH_URL]


def test_a_connector_does_not_answer_for_the_health_of_its_source(connector: ProductPagesConnector) -> None:
    # Health depends on earlier runs, and a connector lives for one (D13).
    assert not hasattr(connector, "health")
