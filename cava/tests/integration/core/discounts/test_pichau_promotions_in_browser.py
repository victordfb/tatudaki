"""The promotions page as a real Chromium returns it, from a server on 127.0.0.1 and never the real site.

The parser accepts only the real Pichau address, so the local page is parsed under that address: what is
checked is the HTML the browser gives back, not where it was loaded from.
"""

import threading
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from cava.app.composition_root import build_coupon_providers
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.browser.playwright_page_loader import open_page_loader
from cava.core.discounts.application.ports.coupon_provider import ScrapedPercent
from cava.core.discounts.infrastructure.providers.pichau.pichau_coupon_provider import PichauCouponProvider
from cava.core.discounts.infrastructure.providers.pichau.pichau_promotions_page import (
    PROMOTIONS_URL,
    parse_promotions_page,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.result import Ok
from tests.conftest import pichau_promotions_page

PROMOTIONS_PATH = "/promocoes"
NOW = datetime(2026, 12, 28, 9, 0, tzinfo=BUSINESS_TIME_ZONE)

pytestmark = [pytest.mark.browser, pytest.mark.usefixtures("chromium")]


@pytest.fixture
def site_url() -> Iterator[str]:
    body = pichau_promotions_page().encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            found = self.path == PROMOTIONS_PATH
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


def test_the_promotions_page_returned_by_the_browser_gives_pich5(site_url: str, tmp_path: Path) -> None:
    with open_page_loader(
        BrowserSettings(tmp_path / "profiles"), SourceId("pichau-promotions"), FakeClock(NOW)
    ) as loader:
        loaded = loader.load(site_url + PROMOTIONS_PATH, "main")

    assert isinstance(loaded, Ok), loaded
    page = replace(loaded.value, requested_url=PROMOTIONS_URL, final_url=PROMOTIONS_URL)
    result = parse_promotions_page(page)
    assert isinstance(result, Ok), result
    [coupon] = result.value.coupons
    assert (coupon.code, coupon.discount, coupon.scoped) == ("PICH5", ScrapedPercent(Decimal(5)), True)
    assert result.value.unreadable == 0


def test_opening_pichau_promotions_gives_its_provider(tmp_path: Path) -> None:
    providers = build_coupon_providers(BrowserSettings(tmp_path / "profiles"), FakeClock(NOW))

    with providers.open("pichau-promotions") as provider:
        assert isinstance(provider, PichauCouponProvider)
