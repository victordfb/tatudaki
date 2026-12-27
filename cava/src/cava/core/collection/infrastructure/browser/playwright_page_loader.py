from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from http import HTTPStatus

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, Response, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.browser.page_loader import RobotsAnswer
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result

_MAX_ROBOTS_REDIRECTS = 5  # RFC 9309
_SERVED_FROM_CACHE = "performance.getEntriesByType('navigation')[0]?.transferSize === 0"


class PlaywrightPageLoader:
    """`PageLoader` over one browser page; it must be used in the thread that opened it.

    It never hides that the browser is automated: no stealth, no changed user agent. It does not use `page.route`
    either, because request interception turns off the browser's HTTP cache.
    """

    def __init__(self, page: Page, timeout: timedelta, clock: Clock) -> None:
        self._page = page
        self._timeout_milliseconds = timeout.total_seconds() * 1000
        self._clock = clock
        self._user_agent = str(page.evaluate("navigator.userAgent"))

    @property
    def user_agent(self) -> str:
        return self._user_agent

    def load(self, url: str, wait_for: str | None) -> Result[LoadedPage, ConnectorFailure]:
        try:
            navigation = self._navigate(url)
            if isinstance(navigation, Err):
                return navigation
            response = navigation.value
            if wait_for is not None and response.status < HTTPStatus.BAD_REQUEST:
                self._page.wait_for_selector(wait_for, state="attached", timeout=self._timeout_milliseconds)
            return Ok(
                LoadedPage(
                    requested_url=url,
                    final_url=self._page.url,
                    status=response.status,
                    html=self._page.content(),
                    loaded_at=self._clock.now(),
                )
            )
        except PlaywrightError as error:
            no_answer = "net::" in _first_line_of(error)
            return Err(self._failure_of(error, url, FailureKind.UNREACHABLE if no_answer else FailureKind.UNREADABLE))

    def fetch_robots(self, robots_url: str) -> Result[RobotsAnswer, ConnectorFailure]:
        try:
            # The context's own request client: same cookies and user agent as the pages.
            response = self._page.context.request.get(
                robots_url, max_redirects=_MAX_ROBOTS_REDIRECTS, timeout=self._timeout_milliseconds
            )
            return Ok(RobotsAnswer(response.status, response.body().decode("utf-8-sig", errors="replace")))
        except PlaywrightError as error:
            return Err(self._failure_of(error, robots_url, FailureKind.UNREACHABLE))

    def _navigate(self, url: str) -> Result[Response, ConnectorFailure]:
        response = self._page.goto(url, timeout=self._timeout_milliseconds)
        if self._page.evaluate(_SERVED_FROM_CACHE):
            # A site may let browsers keep a page for hours; the price in that copy is not one seen now.
            response = self._page.reload(timeout=self._timeout_milliseconds)
            if self._page.evaluate(_SERVED_FROM_CACHE):
                return Err(ConnectorFailure(FailureKind.UNREADABLE, f"{url} still came from a cache after a reload"))
        if response is None:
            return Err(ConnectorFailure(FailureKind.UNREADABLE, f"{url} gave no answer to read"))
        return Ok(response)

    def _failure_of(self, error: PlaywrightError, url: str, kind: FailureKind) -> ConnectorFailure:
        if self._page.is_closed():  # no later read can work, so this ends the run instead of failing one read
            raise RuntimeError(f"the browser closed while reading {url}") from None
        if isinstance(error, PlaywrightTimeoutError):
            return ConnectorFailure(FailureKind.TIMEOUT, f"{url} did not load in time")
        return ConnectorFailure(kind, f"{url}: {_first_line_of(error)}")


@contextmanager
def open_page_loader(settings: BrowserSettings, source_id: SourceId, clock: Clock) -> Iterator[PlaywrightPageLoader]:
    """A browser on the source's own profile, so that its cookies and cache last between runs and stay apart."""
    profile_directory = settings.profiles_directory / source_id.value
    profile_directory.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            profile_directory,
            headless=settings.headless,
            accept_downloads=False,
            service_workers="block",  # a site's worker could answer page loads with an old price from its own store
        )
        try:
            page = context.pages[0] if context.pages else context.new_page()
            yield PlaywrightPageLoader(page, settings.navigation_timeout, clock)
        finally:
            context.close()


def _first_line_of(error: PlaywrightError) -> str:
    # The following lines are Playwright's call log, which can hold request headers and cookies.
    return error.message.partition("\n")[0]
