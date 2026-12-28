from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import pytest

import cava.core.discounts.infrastructure.playwright_coupon_providers as module
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.browser.page_reader import PageReader
from cava.core.collection.infrastructure.browser.polite_page_reader import PolitePageReader
from cava.core.discounts.application.ports.coupon_provider import CouponProviderInfo, CouponsRead
from cava.core.discounts.infrastructure.playwright_coupon_providers import PlaywrightCouponProviders
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.result import Ok, Result

NOW = datetime(2026, 12, 28, 9, 0, tzinfo=BUSINESS_TIME_ZONE)
FIRST, SECOND = CouponProviderInfo("first-promotions", "First"), CouponProviderInfo("second-promotions", "Second")


class ReaderHolder:
    def __init__(self, reader: PageReader) -> None:
        self.reader = reader

    def fetch(self) -> Result[CouponsRead, object]:
        return Ok(CouponsRead(()))


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Path, SourceId, object, str]]:
    calls: list[tuple[Path, SourceId, object, str]] = []

    @contextmanager
    def fake_open_page_loader(settings: BrowserSettings, source_id: SourceId, clock: object) -> Iterator[object]:
        calls.append((settings.profiles_directory, source_id, clock, "open"))
        try:
            yield object()
        finally:
            calls.append((settings.profiles_directory, source_id, clock, "close"))

    monkeypatch.setattr(module, "open_page_loader", fake_open_page_loader)
    return calls


def providers_of(tmp_path: Path, clock: FakeClock | None = None) -> PlaywrightCouponProviders:
    return PlaywrightCouponProviders(
        BrowserSettings(tmp_path / "profiles"),
        clock or FakeClock(NOW),
        {FIRST: ReaderHolder, SECOND: ReaderHolder},  # type: ignore[dict-item]
    )


def test_it_lists_its_providers_in_registration_order(tmp_path: Path) -> None:
    assert providers_of(tmp_path).providers() == (FIRST, SECOND)


def test_two_providers_cannot_share_an_id(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="same id"):
        PlaywrightCouponProviders(
            BrowserSettings(tmp_path / "profiles"),
            FakeClock(NOW),
            {FIRST: ReaderHolder, CouponProviderInfo("first-promotions", "Again"): ReaderHolder},  # type: ignore[dict-item]
        )


def test_opening_a_provider_uses_its_own_browser_profile_and_releases_it(
    tmp_path: Path, opened: list[tuple[Path, SourceId, object, str]]
) -> None:
    clock = FakeClock(NOW)

    with providers_of(tmp_path, clock).open("second-promotions") as provider:
        assert isinstance(provider, ReaderHolder)
        assert isinstance(provider.reader, PolitePageReader)
        assert [(call[1], call[3]) for call in opened] == [(SourceId("second-promotions"), "open")]
        assert opened[0][0] == tmp_path / "profiles"
        assert opened[0][2] is clock

    assert [(call[1], call[3]) for call in opened] == [
        (SourceId("second-promotions"), "open"),
        (SourceId("second-promotions"), "close"),
    ]


def test_the_browser_is_released_when_the_run_raises(
    tmp_path: Path, opened: list[tuple[Path, SourceId, object, str]]
) -> None:
    with pytest.raises(RuntimeError), providers_of(tmp_path).open("first-promotions"):
        raise RuntimeError("boom")

    assert opened[-1][3] == "close"


def test_each_provider_has_its_own_pacer_and_it_survives_between_runs(
    tmp_path: Path, opened: list[tuple[Path, SourceId, object, str]]
) -> None:
    providers = providers_of(tmp_path)

    def pacer_of(provider_id: str) -> object:
        with providers.open(provider_id) as provider:
            assert isinstance(provider, ReaderHolder)
            assert isinstance(provider.reader, PolitePageReader)
            return provider.reader._pacer

    first_a, first_b, second = pacer_of("first-promotions"), pacer_of("first-promotions"), pacer_of("second-promotions")

    assert first_a is first_b
    assert first_a is not second


def test_opening_an_unregistered_provider_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(KeyError), providers_of(tmp_path).open("nope"):
        pass
