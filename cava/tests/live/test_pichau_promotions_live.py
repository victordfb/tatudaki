"""Reads the real Pichau promotions page, at Cava's polite pace. It checks the shape of the answer, because
the coupons change. The saved page is hand-built, so this is what shows whether the parser fits the real page."""

from pathlib import Path

import pytest

from cava.app.composition_root import build_coupon_providers
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.shared_kernel.clock import SaoPauloClock
from cava.core.shared_kernel.result import Err

pytestmark = pytest.mark.live


def test_the_pichau_promotions_page_is_read(tmp_path: Path) -> None:
    providers = build_coupon_providers(BrowserSettings(tmp_path / "profiles"), SaoPauloClock())

    with providers.open("pichau-promotions") as provider:
        result = provider.fetch()

    if isinstance(result, Err):
        pytest.fail(f"the promotions page failed: {result.error.kind}: {result.error.detail}")
    read = result.value
    for coupon in read.coupons:
        assert coupon.code.strip()
        assert " " not in coupon.code.strip()
        assert coupon.terms.strip()
    assert read.coupons or read.unreadable == 0, "the page has cards, but none could be read"
