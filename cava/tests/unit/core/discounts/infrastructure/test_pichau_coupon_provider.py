from datetime import datetime

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.infrastructure.browser.calculator_script import CalculatorScript
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.discounts.application.ports.coupon_provider import CouponProviderFailure, CouponProviderInfo
from cava.core.discounts.infrastructure.providers.pichau.pichau_coupon_provider import (
    PICHAU_PROMOTIONS,
    PichauCouponProvider,
)
from cava.core.discounts.infrastructure.providers.pichau.pichau_promotions_page import PROMOTIONS_URL
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.result import Err, Ok, Result
from tests.conftest import pichau_promotions_page

LOADED_AT = datetime(2026, 12, 28, 9, 0, tzinfo=BUSINESS_TIME_ZONE)


class OnePageReader:
    def __init__(self, answer: Result[LoadedPage, ConnectorFailure]) -> None:
        self.answer = answer
        self.reads: list[tuple[str, str | None]] = []

    def read(self, url: str, wait_for: str | None = None) -> Result[LoadedPage, ConnectorFailure]:
        self.reads.append((url, wait_for))
        return self.answer

    def run(self, script: CalculatorScript) -> Result[LoadedPage, ConnectorFailure]:
        raise AssertionError("this test reads no calculator")


def page(html: str, status: int = 200, final_url: str = PROMOTIONS_URL) -> Result[LoadedPage, ConnectorFailure]:
    return Ok(LoadedPage(PROMOTIONS_URL, final_url, status, html, LOADED_AT))


def test_the_provider_is_pichau_promotions_for_the_pichau_source() -> None:
    assert CouponProviderInfo("pichau-promotions", "Pichau") == PICHAU_PROMOTIONS


def test_it_reads_the_one_promotions_page_once_and_returns_its_coupons() -> None:
    reader = OnePageReader(page(pichau_promotions_page()))

    result = PichauCouponProvider(reader).fetch()

    assert reader.reads == [(PROMOTIONS_URL, "main")]
    assert isinstance(result, Ok)
    assert [coupon.code for coupon in result.value.coupons] == ["PICH5"]


def test_a_page_that_cannot_be_read_is_a_failure_with_the_readers_kind_and_detail() -> None:
    reader = OnePageReader(Err(ConnectorFailure(FailureKind.TIMEOUT, "took too long")))

    assert PichauCouponProvider(reader).fetch() == Err(CouponProviderFailure("timeout", "took too long"))


def test_a_human_check_is_reported_with_its_kind() -> None:
    reader = OnePageReader(Err(ConnectorFailure(FailureKind.HUMAN_CHECK, "asked for a person")))

    result = PichauCouponProvider(reader).fetch()

    assert isinstance(result, Err)
    assert result.error.kind == "human_check"


def test_a_page_that_cannot_be_parsed_is_a_failure_without_page_content() -> None:
    reader = OnePageReader(page(pichau_promotions_page("unreadable")))

    result = PichauCouponProvider(reader).fetch()

    assert isinstance(result, Err)
    assert result.error.kind == "unreadable"
    assert "Aproveite" not in result.error.detail


def test_an_error_status_is_a_failure() -> None:
    result = PichauCouponProvider(OnePageReader(page(pichau_promotions_page(), status=503))).fetch()

    assert isinstance(result, Err)


def test_an_empty_promotions_page_is_a_read_with_no_coupons() -> None:
    result = PichauCouponProvider(OnePageReader(page(pichau_promotions_page("empty")))).fetch()

    assert isinstance(result, Ok)
    assert result.value.coupons == ()
