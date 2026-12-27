"""Reads the real Terabyte, at Cava's polite pace. It checks the shape of the answers, because the values change."""

from pathlib import Path

import pytest

from cava.app.composition_root import build_source_connectors
from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Seller
from cava.core.collection.domain.observation import ObservedListing
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.connectors.terabyte.terabyte_connector import TERABYTE
from cava.core.shared_kernel.clock import SaoPauloClock
from cava.core.shared_kernel.result import Err, Result

pytestmark = pytest.mark.live


def answer_of[T](result: Result[T, ConnectorFailure], action: str) -> T:
    if isinstance(result, Err):
        pytest.fail(f"{action} failed: {result.error.kind}: {result.error.detail}")
    return result.value


def assert_looks_like_a_terabyte_listing(listing: ObservedListing) -> None:
    prices = [price for price in (listing.card_price, listing.pix_price) if price is not None]
    assert prices or listing.stock == 0
    assert all(price.is_positive() for price in prices)
    assert listing.url.startswith("https://www.terabyteshop.com.br/")
    assert listing.title.strip()
    assert listing.seller == Seller("terabyte", "Terabyte")


def test_terabyte_is_searched_and_refreshed(tmp_path: Path) -> None:
    # One object for both sessions, so that they share the wait between pages.
    connectors = build_source_connectors(BrowserSettings(tmp_path / "profiles"), SaoPauloClock())

    with connectors.open(TERABYTE.source_id) as connector:
        found = answer_of(connector.search(ProductQuery("Ryzen 5 7600")), "the search")
    assert found, "the search found nothing"
    for listing in found:
        assert_looks_like_a_terabyte_listing(listing)
    # Price text that the connector does not recognize would otherwise pass as a missing price.
    both_prices = [listing for listing in found if listing.card_price is not None and listing.pix_price is not None]
    assert both_prices, "no result has both a card and a PIX price"

    # A second session, because the first one would answer from its memory of the run's pages.
    with connectors.open(TERABYTE.source_id) as connector:
        refreshed = answer_of(connector.refresh(Listing.first_seen(found[0])), "the refresh")
    assert isinstance(refreshed, ObservedListing), "the page of a product just found is gone"
    assert_looks_like_a_terabyte_listing(refreshed)
    assert refreshed.external_id == found[0].external_id
