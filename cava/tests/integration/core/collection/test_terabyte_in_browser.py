"""The Terabyte connector on the HTML that a real Chromium returns, served from 127.0.0.1 and never the real site."""

import threading
from collections.abc import Iterator
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from cava.app.composition_root import build_source_connectors
from cava.core.collection.domain.listing_details import Condition
from cava.core.collection.domain.observation import ObservedListing
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.browser.playwright_page_loader import open_page_loader
from cava.core.collection.infrastructure.connectors.terabyte.terabyte_connector import TERABYTE, TerabyteConnector
from cava.core.collection.infrastructure.connectors.terabyte.terabyte_product_page import parse_product_page
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok
from tests.conftest import terabyte_page

PRODUCT_PATH = "/produto/21621/processador-amd-ryzen-5-7600"
NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)

pytestmark = [pytest.mark.browser, pytest.mark.usefixtures("chromium")]


@pytest.fixture
def site_url() -> Iterator[str]:
    body = terabyte_page("product_ryzen_5_7600").encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            found = self.path == PRODUCT_PATH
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


def test_the_page_returned_by_the_browser_is_parsed(site_url: str, tmp_path: Path) -> None:
    with open_page_loader(BrowserSettings(tmp_path / "profiles"), TERABYTE.source_id, FakeClock(NOW)) as loader:
        result = loader.load(site_url + PRODUCT_PATH, None).and_then(parse_product_page)

    assert isinstance(result, Ok), result
    listing = result.value
    assert isinstance(listing, ObservedListing)
    assert (listing.card_price, listing.pix_price) == (Money.of("1149.90"), Money.of("977.42"))
    codes = listing.identifiers
    assert (codes.gtin, codes.mpn, codes.brand) == ("0730143314442", "100-100001015BOX", "AMD")
    assert codes.model == "Ryzen 5 7600"
    assert listing.external_id == "21621"
    assert (listing.condition, listing.seller.external_id) == (Condition.NEW, "terabyte")
    assert (listing.stock, listing.per_customer_limit, listing.seen_at) == (None, None, NOW)


def test_opening_terabyte_gives_its_connector(tmp_path: Path) -> None:
    connectors = build_source_connectors(BrowserSettings(tmp_path / "profiles"), FakeClock(NOW))

    with connectors.open(TERABYTE.source_id) as connector:
        assert isinstance(connector, TerabyteConnector)
