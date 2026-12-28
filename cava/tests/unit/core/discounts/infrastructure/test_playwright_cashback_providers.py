"""The portal factory with a fake browser: the page loader replaces Chromium, everything else is the real code."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.browser.page_loader import RobotsAnswer
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage, PageReader
from cava.core.discounts.application.ports.cashback_providers import (
    CashbackFetchFailureKind,
    CashbackProvider,
    PortalRate,
)
from cava.core.discounts.infrastructure.providers import playwright_cashback_providers as module
from cava.core.discounts.infrastructure.providers.meliuz.meliuz_cashback_provider import (
    STORES_URL,
    MeliuzCashbackProvider,
)
from cava.core.discounts.infrastructure.providers.playwright_cashback_providers import (
    CashbackPortal,
    PlaywrightCashbackProviders,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.result import Err, Ok, Result

PAGE = (Path(__file__).parents[4] / "fixtures" / "meliuz" / "meliuz_stores.html").read_text(encoding="utf-8")
NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
ORIGIN = STORES_URL.split("/", 3)[:3]
ROBOTS_URL = "/".join(ORIGIN) + "/robots.txt"


@dataclass
class FakeLoader:
    robots: Result[RobotsAnswer, ConnectorFailure] = field(default_factory=lambda: Ok(RobotsAnswer(404, "")))
    pages: dict[str, Result[LoadedPage, ConnectorFailure]] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)
    user_agent: str = "CavaTest/1.0"

    def load(self, url: str, wait_for: str | None) -> Result[LoadedPage, ConnectorFailure]:
        self.calls.append(url)
        return self.pages[url]

    def fetch_robots(self, robots_url: str) -> Result[RobotsAnswer, ConnectorFailure]:
        self.calls.append(robots_url)
        return self.robots


@dataclass
class Browsers:
    loader: FakeLoader
    opened: list[tuple[BrowserSettings, SourceId]] = field(default_factory=list)
    closed: int = 0


@pytest.fixture
def browsers(monkeypatch: pytest.MonkeyPatch) -> Browsers:
    loader = FakeLoader(pages={STORES_URL: Ok(LoadedPage(STORES_URL, STORES_URL, 200, PAGE, NOW))})
    state = Browsers(loader)

    @contextmanager
    def fake_open_page_loader(settings: BrowserSettings, source_id: SourceId, clock: object) -> Iterator[FakeLoader]:
        state.opened.append((settings, source_id))
        try:
            yield state.loader
        finally:
            state.closed += 1

    monkeypatch.setattr(module, "open_page_loader", fake_open_page_loader)
    return state


class Time:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def meliuz(tmp_path: Path, time: Time, name: str = "Méliuz") -> PlaywrightCashbackProviders:
    portal = CashbackPortal(name, SourceId("meliuz"), MeliuzCashbackProvider)
    return PlaywrightCashbackProviders(
        BrowserSettings(tmp_path), FakeClock(NOW), (portal,), monotonic=time.monotonic, sleep=time.sleep
    )


def fetch(providers: PlaywrightCashbackProviders, name: str = "Méliuz") -> Result[tuple[PortalRate, ...], object]:
    with providers.open(name) as provider:
        return provider.fetch()


def test_the_portals_are_listed_by_name(tmp_path: Path) -> None:
    assert meliuz(tmp_path, Time()).names() == ("Méliuz",)


def test_two_portals_with_the_same_name_are_refused(tmp_path: Path) -> None:
    portal = CashbackPortal("Méliuz", SourceId("meliuz"), MeliuzCashbackProvider)

    with pytest.raises(ValueError, match="same name"):
        PlaywrightCashbackProviders(BrowserSettings(tmp_path), FakeClock(NOW), (portal, portal))


def test_an_unknown_portal_cannot_be_opened(tmp_path: Path, browsers: Browsers) -> None:
    with pytest.raises(KeyError), meliuz(tmp_path, Time()).open("Cuponomia"):
        pass
    assert browsers.opened == []


def test_the_browser_opens_on_the_portal_profile_and_is_released_after_the_run(
    tmp_path: Path, browsers: Browsers
) -> None:
    settings = BrowserSettings(tmp_path)
    providers = PlaywrightCashbackProviders(
        settings,
        FakeClock(NOW),
        (CashbackPortal("Méliuz", SourceId("meliuz"), MeliuzCashbackProvider),),
        monotonic=Time().monotonic,
        sleep=Time().sleep,
    )

    with providers.open("Méliuz") as provider:
        assert browsers.closed == 0
        assert isinstance(provider, MeliuzCashbackProvider)

    assert browsers.opened == [(settings, SourceId("meliuz"))]
    assert browsers.closed == 1


def test_the_browser_is_released_when_the_run_fails(tmp_path: Path, browsers: Browsers) -> None:
    with pytest.raises(RuntimeError), meliuz(tmp_path, Time()).open("Méliuz"):
        raise RuntimeError("boom")

    assert browsers.closed == 1


def test_the_page_is_read_after_robots_txt_and_the_stores_are_returned(tmp_path: Path, browsers: Browsers) -> None:
    result = fetch(meliuz(tmp_path, Time()))

    assert browsers.loader.calls == [ROBOTS_URL, STORES_URL]
    assert isinstance(result, Ok)
    assert result.value[0] == PortalRate("Kabum", Decimal("3"))


def test_a_page_robots_txt_forbids_is_never_loaded(tmp_path: Path, browsers: Browsers) -> None:
    browsers.loader.robots = Ok(RobotsAnswer(200, "User-agent: *\nDisallow: /desconto\n"))

    result = fetch(meliuz(tmp_path, Time()))

    assert isinstance(result, Err)
    assert result.error.kind is CashbackFetchFailureKind.DISALLOWED  # type: ignore[attr-defined]
    assert browsers.loader.calls == [ROBOTS_URL]


def test_a_failing_robots_server_leaves_the_site_alone(tmp_path: Path, browsers: Browsers) -> None:
    browsers.loader.robots = Ok(RobotsAnswer(503, ""))

    result = fetch(meliuz(tmp_path, Time()))

    assert isinstance(result, Err)
    assert STORES_URL not in browsers.loader.calls


def test_a_human_check_is_reported_and_not_bypassed(tmp_path: Path, browsers: Browsers) -> None:
    check = "<html><head><title>Just a moment...</title></head><body><main>espere</main></body></html>"
    browsers.loader.pages[STORES_URL] = Ok(LoadedPage(STORES_URL, STORES_URL, 403, check, NOW))

    result = fetch(meliuz(tmp_path, Time()))

    assert isinstance(result, Err)
    assert result.error.kind is CashbackFetchFailureKind.HUMAN_CHECK  # type: ignore[attr-defined]
    assert browsers.loader.calls == [ROBOTS_URL, STORES_URL]


def test_an_http_error_is_unreachable_and_a_timeout_is_retried_once(tmp_path: Path, browsers: Browsers) -> None:
    browsers.loader.pages[STORES_URL] = Err(ConnectorFailure(FailureKind.TIMEOUT, "took too long"))

    result = fetch(meliuz(tmp_path, Time()))

    assert isinstance(result, Err)
    assert result.error.kind is CashbackFetchFailureKind.TIMEOUT  # type: ignore[attr-defined]
    assert browsers.loader.calls == [ROBOTS_URL, STORES_URL, STORES_URL]


def test_a_page_that_is_not_a_store_list_is_unreadable(tmp_path: Path, browsers: Browsers) -> None:
    other = "<html><body><main><h1>Em manutenção</h1></main></body></html>"
    browsers.loader.pages[STORES_URL] = Ok(LoadedPage(STORES_URL, STORES_URL, 200, other, NOW))

    result = fetch(meliuz(tmp_path, Time()))

    assert isinstance(result, Err)
    assert result.error.kind is CashbackFetchFailureKind.UNREADABLE  # type: ignore[attr-defined]


def test_the_pages_of_one_run_are_at_least_the_polite_interval_apart(tmp_path: Path, browsers: Browsers) -> None:
    time = Time()

    fetch(meliuz(tmp_path, time))

    assert time.slept
    assert min(time.slept) > 0
    assert sum(time.slept) >= timedelta(seconds=3).total_seconds() - 1e-9


def test_the_wait_also_applies_from_one_run_to_the_next_run_of_the_same_instance(
    tmp_path: Path, browsers: Browsers
) -> None:
    time = Time()
    providers = meliuz(tmp_path, time)
    fetch(providers)
    slept_after_first = list(time.slept)
    time.now += 0.5

    fetch(providers)

    assert len(time.slept) > len(slept_after_first)
    assert time.slept[len(slept_after_first)] > 0


def test_a_new_run_does_not_reuse_a_page_from_the_run_before(tmp_path: Path, browsers: Browsers) -> None:
    providers = meliuz(tmp_path, Time())

    fetch(providers)
    fetch(providers)

    assert browsers.loader.calls.count(STORES_URL) == 2
    assert browsers.closed == 2


def test_the_provider_is_built_only_from_a_page_reader(tmp_path: Path, browsers: Browsers) -> None:
    seen: list[PageReader] = []

    def factory(reader: PageReader) -> CashbackProvider:
        seen.append(reader)
        return MeliuzCashbackProvider(reader)

    providers = PlaywrightCashbackProviders(
        BrowserSettings(tmp_path), FakeClock(NOW), (CashbackPortal("Méliuz", SourceId("meliuz"), factory),)
    )

    with providers.open("Méliuz"):
        pass

    assert len(seen) == 1
    assert not hasattr(seen[0], "fetch_robots")
