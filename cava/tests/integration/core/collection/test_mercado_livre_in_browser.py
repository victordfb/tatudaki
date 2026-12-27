"""The Mercado Livre connector on the HTML that a real Chromium returns, served from 127.0.0.1, never the real site."""

import threading
from collections.abc import Iterator
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from cava.app.composition_root import build_source_connectors
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.observation import ObservedListing
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.browser.playwright_page_loader import open_page_loader
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_connector import (
    MERCADO_LIVRE,
    MercadoLivreConnector,
)
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_offer import Offer
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_sellers_page import (
    SellersPage,
    parse_sellers_page,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok
from tests.conftest import mercado_livre_page

SELLERS_PATH = "/p/MLB21621/s"
NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)

pytestmark = [pytest.mark.browser, pytest.mark.usefixtures("chromium")]


@pytest.fixture
def site_url() -> Iterator[str]:
    body = mercado_livre_page("sellers_two").encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            found = self.path == SELLERS_PATH
            self.send_response(200 if found else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            if found:
                self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_the_page_returned_by_the_browser_gives_both_offers(site_url: str, tmp_path: Path) -> None:
    with open_page_loader(BrowserSettings(tmp_path / "profiles"), MERCADO_LIVRE.source_id, FakeClock(NOW)) as loader:
        result = loader.load(site_url + SELLERS_PATH, None).and_then(parse_sellers_page)

    assert isinstance(result, Ok), result
    page = result.value
    assert isinstance(page, SellersPage)
    offers = [listed.offer.value for listed in page.offers if isinstance(listed.offer, Ok)]
    assert [
        (offer.item_id, offer.seller, offer.prices.card, offer.prices.pix, offer.declared_condition, offer.stock)
        for offer in offers
        if isinstance(offer, Offer)
    ] == [
        ("MLB4000000001", Seller("1001", "ABC", "platinum"), Money.of("1020.00"), None, Condition.NEW, 5),
        ("MLB4000000002", Seller("1002", "XYZ", "gold"), Money.of("1035.00"), None, Condition.NEW, 5),
    ]


def test_opening_mercado_livre_gives_a_connector_that_refreshes_a_listing(site_url: str, tmp_path: Path) -> None:
    listing = Listing.first_seen(
        ObservedListing(
            source_id=MERCADO_LIVRE.source_id,
            external_id="MLB4000000002",
            seller=Seller("1002", "XYZ"),
            url=f"{site_url}/p/MLB21621?pdp_filters=item_id:MLB4000000002",
            title="Ryzen 5 7600",
            condition=Condition.NEW,
            card_price=Money.of("1.00"),
            pix_price=None,
            stock=None,
            seen_at=NOW,
        )
    )
    connectors = build_source_connectors(BrowserSettings(tmp_path / "profiles"), FakeClock(NOW))

    with connectors.open(MERCADO_LIVRE.source_id) as connector:
        assert isinstance(connector, MercadoLivreConnector)
        result = connector.refresh(listing)

    assert isinstance(result, Ok), result
    assert isinstance(result.value, ObservedListing)
    assert result.value.card_price == Money.of("1035.00")
