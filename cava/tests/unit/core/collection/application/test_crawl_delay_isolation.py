"""`CollectOffers` over the real `PolitePageReader` and pacers, with a fake browser session and fake time."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import pytest

from cava.core.collection.application.commands.collect_offers import CollectOffers, SourceRunOutcome
from cava.core.collection.application.handlers.collect_offers_handler import CollectOffersHandler
from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.observation import ObservedListing
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.browser import playwright_source_connectors
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.browser.page_loader import RobotsAnswer
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage, PageReader
from cava.core.collection.infrastructure.browser.playwright_source_connectors import PlaywrightSourceConnectors
from cava.core.collection.infrastructure.in_memory import (
    FakeSourceConnector,
    InMemoryCollectionRunRepository,
    InMemoryListingRepository,
    InMemorySourceHealthRepository,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok, Result

TERABYTE, KABUM = Source(SourceId("terabyte"), "Terabyte"), Source(SourceId("kabum"), "Kabum")
NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
TERABYTE_ROBOTS = "https://terabyte.example/robots.txt"


class FakeWeb:
    """Every site of the test, and the time spent waiting for them; each request takes 1 s."""

    user_agent = "Chrome"

    def __init__(self) -> None:
        self.robots: dict[str, str] = {}
        self.requests: list[str] = []
        self.sleeps: list[float] = []
        self.now = 0.0

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def load(self, url: str, wait_for: str | None) -> Result[LoadedPage, ConnectorFailure]:
        self._request(url)
        return Ok(LoadedPage(url, url, 200, "", NOW))

    def fetch_robots(self, robots_url: str) -> Result[RobotsAnswer, ConnectorFailure]:
        self._request(robots_url)
        return Ok(RobotsAnswer(200, self.robots.get(robots_url, "")))

    def requests_to(self, source: Source) -> list[str]:
        return [url for url in self.requests if url.startswith(f"https://{source.source_id.value}.example/")]

    def _request(self, url: str) -> None:
        self.requests.append(url)
        self.now += 1


class SearchingConnector(FakeSourceConnector):
    """Every search reads one page, which sells one part."""

    def __init__(self, reader: PageReader, source: Source) -> None:
        super().__init__()
        self._reader = reader
        self._source = source

    def search(self, query: ProductQuery) -> Result[tuple[ObservedListing, ...], ConnectorFailure]:
        source_id = self._source.source_id
        url = f"https://{source_id.value}.example/{query.text}"

        def listings_on(page: LoadedPage) -> tuple[ObservedListing, ...]:
            return (
                ObservedListing(
                    source_id=source_id,
                    external_id=query.text,
                    seller=Seller(source_id.value, self._source.name),
                    url=url,
                    title=query.text,
                    condition=Condition.NEW,
                    card_price=Money.of("10.00"),
                    pix_price=None,
                    stock=None,
                    seen_at=page.loaded_at,
                ),
            )

        return self._reader.read(url).map(listings_on)


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> FakeWeb:
    web = FakeWeb()

    @contextmanager
    def open_fake_session(*_: object) -> Iterator[FakeWeb]:
        yield web

    monkeypatch.setattr(playwright_source_connectors, "open_page_loader", open_fake_session)
    return web


def handler_over(web: FakeWeb) -> CollectOffersHandler:
    clock = FakeClock(NOW)
    connectors = PlaywrightSourceConnectors(
        BrowserSettings(Path("unused")),
        clock,
        {
            TERABYTE: lambda reader: SearchingConnector(reader, TERABYTE),
            KABUM: lambda reader: SearchingConnector(reader, KABUM),
        },
        monotonic=lambda: web.now,
        sleep=web.sleep,
    )
    return CollectOffersHandler(
        connectors,
        InMemoryListingRepository(),
        InMemoryCollectionRunRepository(),
        InMemorySourceHealthRepository(),
        clock,
    )


def collect(handler: CollectOffersHandler, *searches: str, source: Source | None = None) -> list[SourceRunOutcome]:
    result = handler.handle(CollectOffers(searches, () if source is None else (source.source_id.value,)))
    assert isinstance(result, Ok)
    return list(result.value.runs)


@pytest.mark.parametrize(("delay", "named"), [("86400", "86400 s"), ("60.5", "60.5 s"), ("1e300", ""), ("inf", "")])
def test_a_site_asking_for_too_long_a_delay_does_not_hold_up_the_others(delay: str, named: str, web: FakeWeb) -> None:
    web.robots[TERABYTE_ROBOTS] = f"User-agent: *\nCrawl-delay: {delay}\n"

    terabyte, kabum = collect(handler_over(web), "ryzen", "b650", "rtx", "ssd")

    assert (terabyte.status, terabyte.failure_kind, terabyte.snapshots) == ("failed", "disallowed", 0)
    assert terabyte.failure_detail is not None
    assert named in terabyte.failure_detail
    assert "60 s" in terabyte.failure_detail
    assert web.requests_to(TERABYTE) == [TERABYTE_ROBOTS]
    assert (kabum.status, kabum.snapshots) == ("completed", 4)
    assert max(web.sleeps) <= 3


def test_a_refused_delay_is_checked_again_and_does_not_slow_later_runs(web: FakeWeb) -> None:
    handler = handler_over(web)
    web.robots[TERABYTE_ROBOTS] = "User-agent: *\nCrawl-delay: 86400\n"
    [refused] = collect(handler, "ryzen", source=TERABYTE)
    web.robots[TERABYTE_ROBOTS] = ""

    [accepted] = collect(handler, "ryzen", "b650", source=TERABYTE)

    assert (refused.status, accepted.status, accepted.snapshots) == ("failed", "completed", 2)
    assert web.sleeps == [3, 3, 3]


def test_a_delay_of_exactly_a_minute_is_respected(web: FakeWeb) -> None:
    web.robots[TERABYTE_ROBOTS] = "User-agent: *\nCrawl-delay: 60\n"

    [terabyte] = collect(handler_over(web), "ryzen", "b650", source=TERABYTE)

    assert (terabyte.status, terabyte.snapshots) == ("completed", 2)
    assert web.sleeps == [60, 60]
