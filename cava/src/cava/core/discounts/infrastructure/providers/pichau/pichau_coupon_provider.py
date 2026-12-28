from cava.core.collection.infrastructure.browser.page_reader import PageReader
from cava.core.discounts.application.ports.coupon_provider import (
    CouponProviderFailure,
    CouponProviderInfo,
    CouponsRead,
)
from cava.core.discounts.infrastructure.providers.pichau.pichau_promotions_page import (
    PROMOTIONS_URL,
    parse_promotions_page,
)
from cava.core.shared_kernel.result import Err, Ok, Result

PICHAU_PROMOTIONS = CouponProviderInfo("pichau-promotions", "Pichau")


class PichauCouponProvider:
    """Reads the coupons Pichau publishes on its promotions page, without an account (BR-DSC-13)."""

    def __init__(self, reader: PageReader) -> None:
        self._reader = reader

    def fetch(self) -> Result[CouponsRead, CouponProviderFailure]:
        loaded = self._reader.read(PROMOTIONS_URL, wait_for="main")
        if isinstance(loaded, Err):
            return Err(CouponProviderFailure(loaded.error.kind.value, loaded.error.detail))
        match parse_promotions_page(loaded.value):
            case Ok(value=read):
                return Ok(read)
            case Err(error=failure):
                return Err(CouponProviderFailure(failure.kind.value, failure.detail))
