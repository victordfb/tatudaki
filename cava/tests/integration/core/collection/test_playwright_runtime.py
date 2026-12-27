"""The browser runtime on a real Chromium, against a server on 127.0.0.1 and never a real site."""

import re
import socket
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import BrowserContext, BrowserType, sync_playwright
from playwright.sync_api import Error as PlaywrightError

from cava.app.composition_root import build_mediator, build_source_connectors
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.application.commands.collect_offers import CollectOffers, SourceRunOutcome
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition, ListingKey, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.domain.shipping import BasketItem, Cep, ShippingQuote
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage, PageReader
from cava.core.collection.infrastructure.browser.playwright_page_loader import PlaywrightPageLoader, open_page_loader
from cava.core.collection.infrastructure.browser.playwright_source_connectors import PlaywrightSourceConnectors
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_connector import MERCADO_LIVRE
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.planning.infrastructure.in_memory import (
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result
from tests.conftest import mercado_livre_page

KABUM, PICHAU = Source(SourceId("kabum"), "Kabum"), Source(SourceId("pichau"), "Pichau")
NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
SHORT_TIMEOUT = timedelta(seconds=3)  # a slow CI machine needs more than 700 ms for its first page
TOO_SLOW = 2 * SHORT_TIMEOUT.total_seconds()

pytestmark = [pytest.mark.browser, pytest.mark.usefixtures("chromium")]


@dataclass
class Answer:
    body: str = "<p>ok</p>"
    status: int = 200
    headers: Mapping[str, str] = field(default_factory=dict)
    delay: float = 0.0


@dataclass(frozen=True)
class Request:
    path: str
    headers: Mapping[str, str]


class Site:
    """A small web shop; a path without an answer is a 404, robots.txt included."""

    def __init__(self) -> None:
        self.answers: dict[str, Answer] = {}
        self.requests: list[Request] = []
        site = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"  # Chromium ignores the ETag of an HTTP/1.0 answer

            def do_GET(self) -> None:
                if self.path != "/favicon.ico":
                    site.requests.append(
                        Request(self.path, {name.lower(): text for name, text in self.headers.items()})
                    )
                answer = site.answers.get(self.path, Answer("<p>not found</p>", 404))
                time.sleep(answer.delay)
                etag = answer.headers.get("ETag")
                unchanged = etag is not None and self.headers.get("If-None-Match") == etag
                body = b"" if unchanged else answer.body.encode()
                try:
                    self.send_response(304 if unchanged else answer.status)
                    for name, value in answer.headers.items():
                        self.send_header(name, value)
                    if not unchanged:
                        if "Content-Type" not in answer.headers:
                            self.send_header("Content-Type", "text/html; charset=utf-8")
                        self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:
                    pass  # the browser gave up waiting

            def log_message(self, format: str, *args: Any) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def paths(self) -> list[str]:
        return [request.path for request in self.requests]

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def site() -> Iterator[Site]:
    site = Site()
    yield site
    site.close()


@dataclass
class Launches:
    options: list[dict[str, Any]] = field(default_factory=list)
    contexts: list[BrowserContext] = field(default_factory=list)
    closed: int = 0

    def count_close(self, _: BrowserContext) -> None:
        self.closed += 1


@pytest.fixture
def launches(monkeypatch: pytest.MonkeyPatch) -> Launches:
    """Records how browsers are launched; they always run headless, so that no window opens during the tests."""
    recorded = Launches()
    launch = BrowserType.launch_persistent_context

    def spy(self: BrowserType, user_data_dir: Path, **options: Any) -> BrowserContext:
        recorded.options.append(options)
        context = launch(self, user_data_dir, **{**options, "headless": True})
        context.on("close", recorded.count_close)
        recorded.contexts.append(context)
        return context

    monkeypatch.setattr(BrowserType, "launch_persistent_context", spy)
    return recorded


@pytest.fixture
def settings(tmp_path: Path) -> BrowserSettings:
    return BrowserSettings(tmp_path / "profiles", navigation_timeout=timedelta(seconds=10))


@pytest.fixture
def loader(settings: BrowserSettings) -> Iterator[PlaywrightPageLoader]:
    with open_page_loader(settings, KABUM.source_id, FakeClock(NOW)) as loader:
        yield loader


@pytest.fixture
def impatient_loader(tmp_path: Path) -> Iterator[PlaywrightPageLoader]:
    settings = BrowserSettings(tmp_path / "profiles", navigation_timeout=SHORT_TIMEOUT)
    with open_page_loader(settings, KABUM.source_id, FakeClock(NOW)) as loader:
        yield loader


def page_of(result: Result[LoadedPage, ConnectorFailure]) -> LoadedPage:
    assert isinstance(result, Ok), result
    return result.value


def failure_of[T](result: Result[T, ConnectorFailure]) -> ConnectorFailure:
    assert isinstance(result, Err), result
    return result.error


def visit(settings: BrowserSettings, source: Source, url: str) -> LoadedPage:
    """One browser session that reads one page."""
    with open_page_loader(settings, source.source_id, FakeClock(NOW)) as loader:
        return page_of(loader.load(url, None))


@pytest.mark.parametrize("status", [200, 404, 410, 500])
def test_any_http_status_is_a_loaded_page(status: int, site: Site, loader: PlaywrightPageLoader) -> None:
    site.answers["/1"] = Answer("<p>preço</p>", status)

    page = page_of(loader.load(f"{site.url}/1", None))

    assert (page.status, page.requested_url, page.final_url) == (status, f"{site.url}/1", f"{site.url}/1")
    assert "<p>preço</p>" in page.html
    assert page.loaded_at == NOW


def test_an_error_page_does_not_wait_for_the_selector(site: Site, loader: PlaywrightPageLoader) -> None:
    # Waiting for the missing selector would end in a timeout failure, however long the timeout is.
    assert page_of(loader.load(f"{site.url}/gone", ".price")).status == 404


def test_a_redirect_gives_the_final_address(site: Site, loader: PlaywrightPageLoader) -> None:
    site.answers["/old"] = Answer(status=302, headers={"Location": "/new"})
    site.answers["/new"] = Answer("<p>new page</p>")

    page = page_of(loader.load(f"{site.url}/old", None))

    assert (page.requested_url, page.final_url, page.status) == (f"{site.url}/old", f"{site.url}/new", 200)
    assert "new page" in page.html


def test_a_slow_page_is_a_timeout_and_the_next_page_still_loads(
    site: Site, impatient_loader: PlaywrightPageLoader
) -> None:
    site.answers["/slow"] = Answer(delay=TOO_SLOW)
    site.answers["/fast"] = Answer()

    assert failure_of(impatient_loader.load(f"{site.url}/slow", None)).kind is FailureKind.TIMEOUT
    assert page_of(impatient_loader.load(f"{site.url}/fast", None)).status == 200


def test_a_refused_connection_is_unreachable(loader: PlaywrightPageLoader) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        closed_port = probe.getsockname()[1]
    url = f"http://127.0.0.1:{closed_port}"

    assert failure_of(loader.load(f"{url}/1", None)).kind is FailureKind.UNREACHABLE
    assert failure_of(loader.fetch_robots(f"{url}/robots.txt")).kind is FailureKind.UNREACHABLE


def test_content_added_by_a_script_is_waited_for(site: Site, impatient_loader: PlaywrightPageLoader) -> None:
    script = "setTimeout(() => document.body.innerHTML += '<b class=price>10</b>', 200)"
    site.answers["/1"] = Answer(f"<body><script>{script}</script></body>")

    assert 'class="price"' in page_of(impatient_loader.load(f"{site.url}/1", ".price")).html
    assert failure_of(impatient_loader.load(f"{site.url}/1", ".missing")).kind is FailureKind.TIMEOUT


def test_robots_answers_carry_their_status_and_text(site: Site, impatient_loader: PlaywrightPageLoader) -> None:
    missing = impatient_loader.fetch_robots(f"{site.url}/robots.txt")
    site.answers["/robots.txt"] = Answer("User-agent: *\nDisallow: /cart\n")
    found = impatient_loader.fetch_robots(f"{site.url}/robots.txt")
    site.answers["/robots.txt"] = Answer(delay=TOO_SLOW)
    slow = impatient_loader.fetch_robots(f"{site.url}/robots.txt")

    assert isinstance(missing, Ok)
    assert missing.value.status == 404
    assert isinstance(found, Ok)
    assert (found.value.status, found.value.body) == (200, "User-agent: *\nDisallow: /cart\n")
    assert failure_of(slow).kind is FailureKind.TIMEOUT


def test_the_browser_does_not_hide_that_it_is_automated(site: Site, loader: PlaywrightPageLoader) -> None:
    site.answers["/1"] = Answer("<body><script>document.write('webdriver=' + navigator.webdriver)</script></body>")
    site.answers["/robots.txt"] = Answer("")

    loader.fetch_robots(f"{site.url}/robots.txt")
    page = page_of(loader.load(f"{site.url}/1", None))

    assert "<body>" in page.html
    assert "webdriver=true" in page.html
    assert "HeadlessChrome" in loader.user_agent
    assert [request.headers["user-agent"] for request in site.requests] == [loader.user_agent] * 2


def test_each_source_keeps_its_cookies_between_sessions_in_its_own_profile(
    site: Site, settings: BrowserSettings
) -> None:
    site.answers["/1"] = Answer(headers={"Set-Cookie": "visitor=kabum-1; Max-Age=86400"})
    visit(settings, KABUM, f"{site.url}/1")
    site.answers["/1"] = Answer()

    visit(settings, KABUM, f"{site.url}/1")
    visit(settings, PICHAU, f"{site.url}/1")

    assert [request.headers.get("cookie") for request in site.requests] == [None, "visitor=kabum-1", None]
    assert {folder.name for folder in settings.profiles_directory.iterdir()} == {"kabum", "pichau"}


def test_a_price_the_browser_may_cache_is_still_read_from_the_site(site: Site, settings: BrowserSettings) -> None:
    site.answers["/1"] = Answer("<p>1099.90</p>", headers={"Cache-Control": "max-age=86400"})
    visit(settings, KABUM, f"{site.url}/1")
    site.answers["/1"] = Answer("<p>1049.90</p>", headers={"Cache-Control": "max-age=86400"})

    page = visit(settings, KABUM, f"{site.url}/1")

    assert "1049.90" in page.html
    assert site.paths() == ["/1", "/1"]


def test_an_unchanged_page_is_revalidated_with_the_site(site: Site, settings: BrowserSettings) -> None:
    site.answers["/1"] = Answer("<p>1099.90</p>", headers={"ETag": '"v1"', "Cache-Control": "no-cache"})
    visit(settings, KABUM, f"{site.url}/1")

    page = visit(settings, KABUM, f"{site.url}/1")

    assert "1099.90" in page.html
    assert page.status < 400
    assert [request.headers.get("if-none-match") for request in site.requests] == [None, '"v1"']


CACHING_WORKER = """
self.addEventListener('install', event => {
  self.skipWaiting();
  event.waitUntil(caches.open('shop').then(cache => cache.add('/1')));
});
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', event =>
  event.respondWith(caches.match(event.request).then(kept => kept || fetch(event.request))));
"""


def page_with_a_caching_worker(price: str) -> Answer:
    """Marks itself settled once its worker is active and holds the page, or once it is clear there is none."""
    return Answer(f"""<body><p>{price}</p><script>
      const workers = navigator.serviceWorker;
      workers.register('/worker.js')
        .then(registration => registration && workers.ready)
        .catch(() => null)
        .then(() => workers.getRegistrations())
        .then(all => document.body.insertAdjacentHTML('beforeend', `<b class="settled">workers: ${{all.length}}</b>`));
    </script></body>""")


def test_a_sites_worker_cannot_answer_with_an_old_price(site: Site, settings: BrowserSettings) -> None:
    site.answers["/worker.js"] = Answer(CACHING_WORKER, headers={"Content-Type": "text/javascript"})
    pages = []
    for price in ("1099.90", "1049.90"):
        site.answers["/1"] = page_with_a_caching_worker(price)
        with open_page_loader(settings, KABUM.source_id, FakeClock(NOW)) as loader:
            pages.append(page_of(loader.load(f"{site.url}/1", ".settled")).html)

    assert "<p>1099.90</p>" in pages[0]
    assert "<p>1049.90</p>" in pages[1]
    assert all("workers: 0" in html for html in pages)
    assert site.paths() == ["/1", "/1"]  # the worker's script is not even requested


def test_a_worker_already_in_the_profile_never_gives_its_old_price(site: Site, settings: BrowserSettings) -> None:
    site.answers["/worker.js"] = Answer(CACHING_WORKER, headers={"Content-Type": "text/javascript"})
    site.answers["/1"] = page_with_a_caching_worker("1099.90")

    def visit_allowing_workers() -> str:
        profile = settings.profiles_directory / KABUM.source_id.value
        with sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(profile, headless=True)
            page = context.new_page()
            page.goto(f"{site.url}/1")
            page.wait_for_selector(".settled", state="attached")
            html = page.content()
            context.close()
            return html

    assert "workers: 1" in visit_allowing_workers()
    site.answers["/1"] = page_with_a_caching_worker("1049.90")
    assert "<p>1099.90</p>" in visit_allowing_workers()  # the profile does hold a worker with the old price

    with open_page_loader(settings, KABUM.source_id, FakeClock(NOW)) as loader:
        results = [loader.load(f"{site.url}/1", None) for _ in range(2)]

    for result in results:
        if isinstance(result, Ok):
            assert "<p>1049.90</p>" in result.value.html
        else:
            assert failure_of(result).kind is FailureKind.UNREADABLE
            assert "cache" in failure_of(result).detail


@pytest.mark.parametrize("headless", [True, False])
def test_the_headless_setting_reaches_the_browser(headless: bool, tmp_path: Path, launches: Launches) -> None:
    settings = BrowserSettings(tmp_path) if headless else BrowserSettings(tmp_path, headless=False)

    with open_page_loader(settings, KABUM.source_id, FakeClock(NOW)):
        pass

    assert [options["headless"] for options in launches.options] == [headless]


def test_a_browser_closed_by_someone_else_breaks_the_run_instead_of_one_read(
    site: Site, settings: BrowserSettings, launches: Launches
) -> None:
    with open_page_loader(settings, KABUM.source_id, FakeClock(NOW)) as loader:
        launches.contexts[0].close()

        with pytest.raises(RuntimeError, match="browser closed"):
            loader.load(f"{site.url}/1", None)


class ShopConnector:
    """A tiny connector for `Site` pages such as `<a data-id="1" data-price="10.00">Fan</a>`."""

    def __init__(self, reader: PageReader, source: Source, site_url: str) -> None:
        self._reader = reader
        self._source = source
        self._site_url = site_url

    def search(self, query: ProductQuery) -> Result[tuple[ObservedListing, ...], ConnectorFailure]:
        return self._reader.read(f"{self._site_url}/search/{query.text}").map(self._listings_on)

    def refresh(self, listing: Listing) -> Result[ObservedListing | ListingGone, ConnectorFailure]:
        def answer(page: LoadedPage) -> ObservedListing | ListingGone:
            return ListingGone() if page.status in (404, 410) else self._listings_on(page)[0]

        return self._reader.read(listing.url).map(answer)

    def shipping_quote(
        self, basket: tuple[BasketItem, ...], cep: Cep
    ) -> Result[ShippingQuote | None, ConnectorFailure]:
        return Ok(None)

    def _listings_on(self, page: LoadedPage) -> tuple[ObservedListing, ...]:
        source_id = self._source.source_id
        return tuple(
            ObservedListing(
                source_id=source_id,
                external_id=external_id,
                seller=Seller(source_id.value, self._source.name),
                url=f"{self._site_url}/product/{external_id}",
                title=title,
                condition=Condition.NEW,
                card_price=Money.of(price),
                pix_price=None,
                stock=None,
                seen_at=page.loaded_at,
            )
            for external_id, price, title in re.findall(r'data-id="(\w+)" data-price="([\d.]+)">([^<]+)', page.html)
        )


def product(external_id: str, price: str) -> str:
    return f'<a data-id="{external_id}" data-price="{price}">Part {external_id}</a>'


@dataclass
class FakeTime:
    now: float = 0.0
    sleeps: list[float] = field(default_factory=list)

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


type Collect = Callable[..., tuple[SourceRunOutcome, ...]]


@dataclass
class App:
    collect: Collect
    listings: SqliteListingRepository
    clock: FakeClock
    fake_time: FakeTime

    def prices(self, external_id: str) -> list[str]:
        listing = self.listing(external_id)
        snapshots = self.listings.snapshots_of(listing.listing_id)
        return [str(snapshot.card_price.amount) for snapshot in snapshots if snapshot.card_price is not None]

    def listing(self, external_id: str) -> Listing:
        listing = self.listings.find(ListingKey(KABUM.source_id, "kabum", external_id))
        assert listing is not None
        return listing


@pytest.fixture
def app(site: Site, settings: BrowserSettings, tmp_path: Path) -> Iterator[App]:
    """The real mediator, database and browser; Pichau's connector always crashes."""
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    clock, fake_time = FakeClock(NOW), FakeTime()
    crashing = FakeSourceConnector({"part": TimeoutError("page took too long")})
    connectors = PlaywrightSourceConnectors(
        settings,
        clock,
        {PICHAU: lambda reader: crashing, KABUM: lambda reader: ShopConnector(reader, KABUM, site.url)},
        monotonic=fake_time.monotonic,
        sleep=fake_time.sleep,
    )
    mediator = build_mediator(
        engine=engine,
        clock=clock,
        offer_catalog=InMemoryOfferCatalog((), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=connectors,
    )

    def collect(*searches: str, sources: tuple[str, ...] = ()) -> tuple[SourceRunOutcome, ...]:
        result = mediator.send(CollectOffers(searches, sources))
        assert isinstance(result, Ok)
        return result.value.runs

    yield App(collect, SqliteListingRepository(engine), clock, fake_time)
    engine.dispose()


def test_offers_are_collected_end_to_end(site: Site, app: App, launches: Launches) -> None:
    site.answers["/robots.txt"] = Answer("User-agent: *\nDisallow: /search/private\n")
    site.answers["/search/part"] = Answer(product("1", "1099.90") + product("2", "50.00"))
    site.answers["/product/1"] = Answer(product("1", "1049.90"))

    pichau, kabum = app.collect("part")

    assert (pichau.status, pichau.failure_kind) == ("failed", "unexpected")
    assert (kabum.status, kabum.snapshots, kabum.failure_kind) == ("completed", 2, None)
    assert launches.closed == 2  # after the failed run as well

    app.clock.set(NOW + timedelta(hours=3))
    [kabum] = app.collect("private", sources=("kabum",))

    # Listing 1 has a new price, listing 2's page is a 404 and the disallowed search is one failed read.
    assert (kabum.status, kabum.snapshots, kabum.closed_listings, kabum.failed_reads) == ("completed", 1, 1, 1)
    assert app.prices("1") == ["1099.90", "1049.90"]
    assert app.prices("2") == ["50.00"]
    assert app.listing("1").is_open
    assert not app.listing("2").is_open
    assert site.paths() == ["/robots.txt", "/search/part", "/robots.txt", "/product/1", "/product/2"]
    assert app.fake_time.sleeps == [3] * 4  # one before each request but the first, the next run's robots.txt included
    assert launches.closed == 3


def test_a_browser_that_cannot_start_fails_only_that_run(site: Site, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    site.answers["/search/part"] = Answer(product("1", "10.00"))
    launch = BrowserType.launch_persistent_context

    def refuse_pichau(self: BrowserType, user_data_dir: Path, **options: Any) -> BrowserContext:
        if user_data_dir.name == "pichau":
            raise PlaywrightError("Executable doesn't exist")
        return launch(self, user_data_dir, **options)

    monkeypatch.setattr(BrowserType, "launch_persistent_context", refuse_pichau)

    pichau, kabum = app.collect("part")

    assert (pichau.status, pichau.failure_kind) == ("failed", "unexpected")
    assert (kabum.status, kabum.snapshots) == ("completed", 1)


def test_two_sources_cannot_share_an_id(settings: BrowserSettings) -> None:
    same_id = Source(KABUM.source_id, "Kabum again")

    with pytest.raises(ValueError, match="same id"):
        PlaywrightSourceConnectors(
            settings, FakeClock(NOW), {KABUM: lambda _: FakeSourceConnector(), same_id: lambda _: FakeSourceConnector()}
        )


def test_a_redirect_to_a_human_check_is_recognized_and_loaded_once(site: Site, settings: BrowserSettings) -> None:
    sellers_path, check_path = "/p/MLB21621/s", "/gz/account-verification"
    site.answers["/robots.txt"] = Answer("User-agent: *\nDisallow: /gz/\n")
    site.answers[sellers_path] = Answer("", 302, {"Location": f"{check_path}?go=back"})
    site.answers[f"{check_path}?go=back"] = Answer(mercado_livre_page("verification"), 403)
    listing = Listing.first_seen(
        ObservedListing(
            source_id=MERCADO_LIVRE.source_id,
            external_id="MLB4000000002",
            seller=Seller("1002", "XYZ"),
            url=f"{site.url}/p/MLB21621?pdp_filters=item_id:MLB4000000002",
            title="Ryzen 5 7600",
            condition=Condition.NEW,
            card_price=Money.of("1035.00"),
            pix_price=None,
            stock=None,
            seen_at=NOW,
        )
    )

    with build_source_connectors(settings, FakeClock(NOW)).open(MERCADO_LIVRE.source_id) as connector:
        result = connector.refresh(listing)

    detail = f"{site.url}{sellers_path} asked for a human check"
    assert result == Err(ConnectorFailure(FailureKind.HUMAN_CHECK, detail))
    assert site.paths() == ["/robots.txt", sellers_path, f"{check_path}?go=back"]
