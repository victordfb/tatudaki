from contextlib import AbstractContextManager
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.infrastructure.browser.page_loader import RobotsAnswer, ScriptSession
from cava.core.collection.infrastructure.browser.page_pacer import PagePacer
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.browser.polite_page_reader import PolitePageReader
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.result import Err, Ok, Result
from tests.conftest import mercado_livre_page

SITE = "https://shop.example"
ROBOTS = f"{SITE}/robots.txt"
LOADED_AT = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
TIMEOUT = ConnectorFailure(FailureKind.TIMEOUT, "slow")
UNREACHABLE = ConnectorFailure(FailureKind.UNREACHABLE, "refused")
UNREADABLE = ConnectorFailure(FailureKind.UNREADABLE, "broken")
type Answer = int | str | ConnectorFailure  # a status, a redirect target, or no answer


class ScriptedLoader:
    """Takes 1 s of fake time per request. The last answer of a URL repeats; the default is a 200 page."""

    def __init__(
        self,
        robots: str = "",
        answers: dict[str, list[Answer]] | None = None,
        robots_elsewhere: dict[str, str] | None = None,
    ) -> None:
        self.robots: list[RobotsAnswer | ConnectorFailure] = [RobotsAnswer(200, robots)]
        self.answers = answers or {}
        self.robots_elsewhere = robots_elsewhere or {}  # by robots.txt address
        self.now = 0.0
        self.requests: list[str] = []
        self.waited_for: list[str | None] = []
        self.spans: list[tuple[float, float]] = []

    user_agent = "Mozilla/5.0 Chrome/140.0"

    def load(self, url: str, wait_for: str | None) -> Result[LoadedPage, ConnectorFailure]:
        self._request(url)
        self.waited_for.append(wait_for)
        script = self.answers.get(url, [200])
        answer = script.pop(0) if len(script) > 1 else script[0]
        if isinstance(answer, ConnectorFailure):
            return Err(answer)
        status, final_url = (200, answer) if isinstance(answer, str) else (answer, url)
        return Ok(LoadedPage(url, final_url, status, f"<p>{url}</p>", LOADED_AT))

    def fetch_robots(self, robots_url: str) -> Result[RobotsAnswer, ConnectorFailure]:
        self._request(robots_url)
        if robots_url in self.robots_elsewhere:
            return Ok(RobotsAnswer(200, self.robots_elsewhere[robots_url]))
        answer = self.robots.pop(0) if len(self.robots) > 1 else self.robots[0]
        return Err(answer) if isinstance(answer, ConnectorFailure) else Ok(answer)

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def open_script_session(self) -> AbstractContextManager[ScriptSession]:
        raise AssertionError("these tests run no calculator script")

    def pacer(self) -> PagePacer:
        return PagePacer(monotonic=lambda: self.now, sleep=self.sleep)

    def gaps(self) -> list[float]:
        return [later[0] - earlier[1] for earlier, later in zip(self.spans, self.spans[1:], strict=False)]

    def _request(self, url: str) -> None:
        self.requests.append(url)
        self.spans.append((self.now, self.now + 1))
        self.now += 1


def reader_over(loader: ScriptedLoader) -> PolitePageReader:
    return PolitePageReader(loader, loader.pacer())


def failure_of(result: Result[LoadedPage, ConnectorFailure]) -> ConnectorFailure:
    assert isinstance(result, Err)
    return result.error


def test_robots_is_read_first_and_once_and_every_request_is_paced() -> None:
    loader = ScriptedLoader()
    reader = reader_over(loader)

    results = [reader.read(f"{SITE}/{number}") for number in range(5)]

    assert all(isinstance(result, Ok) for result in results)
    assert loader.requests == [ROBOTS, *(f"{SITE}/{number}" for number in range(5))]
    assert loader.gaps() == [3] * 5


def test_the_selector_reaches_the_loader() -> None:
    loader = ScriptedLoader()

    reader_over(loader).read(f"{SITE}/1", wait_for=".price")

    assert loader.waited_for == [".price"]


def test_a_disallowed_page_is_never_requested() -> None:
    loader = ScriptedLoader("User-agent: *\nDisallow: /*?sort=\nDisallow: /cart$\n")
    reader = reader_over(loader)

    assert failure_of(reader.read(f"{SITE}/list?sort=price")).kind is FailureKind.DISALLOWED
    assert failure_of(reader.read(f"{SITE}/cart")).kind is FailureKind.DISALLOWED
    assert isinstance(reader.read(f"{SITE}/cart/help"), Ok)
    assert loader.requests == [ROBOTS, f"{SITE}/cart/help"]


def test_a_redirect_to_a_disallowed_page_drops_its_content() -> None:
    loader = ScriptedLoader("User-agent: *\nDisallow: /private\n", {f"{SITE}/1": [f"{SITE}/private/1"]})
    reader = reader_over(loader)

    assert failure_of(reader.read(f"{SITE}/1")).kind is FailureKind.DISALLOWED
    assert failure_of(reader.read(f"{SITE}/1")).kind is FailureKind.DISALLOWED


def test_a_redirect_to_another_site_checks_that_sites_robots() -> None:
    loader = ScriptedLoader(answers={f"{SITE}/1": ["https://other.example/1"]})

    result = reader_over(loader).read(f"{SITE}/1")

    assert isinstance(result, Ok)
    assert result.value.final_url == "https://other.example/1"
    assert loader.requests == [ROBOTS, f"{SITE}/1", "https://other.example/robots.txt"]
    assert loader.gaps() == [3, 3]


def test_the_same_page_is_loaded_once_per_run_and_again_in_the_next_run() -> None:
    loader = ScriptedLoader()
    pacer = loader.pacer()
    first_run = PolitePageReader(loader, pacer)

    first = first_run.read(f"{SITE}/1")
    again = first_run.read(f"{SITE}/1#reviews")
    PolitePageReader(loader, pacer).read(f"{SITE}/1")

    assert again == first
    assert loader.requests == [ROBOTS, f"{SITE}/1", ROBOTS, f"{SITE}/1"]
    assert loader.gaps() == [3, 3, 3]


def test_the_same_page_awaiting_something_else_is_loaded_again_at_the_normal_pace() -> None:
    loader = ScriptedLoader()
    reader = reader_over(loader)

    for wait_for in (".price", ".stock", None, ".price", ".stock", None):
        assert isinstance(reader.read(f"{SITE}/1", wait_for), Ok)

    assert loader.requests == [ROBOTS, *[f"{SITE}/1"] * 3]
    assert loader.waited_for == [".price", ".stock", None]
    assert loader.gaps() == [3, 3, 3]


@pytest.mark.parametrize("failure", [TIMEOUT, UNREACHABLE])
def test_no_answer_is_retried_once_after_the_wait(failure: ConnectorFailure) -> None:
    loader = ScriptedLoader(answers={f"{SITE}/1": [failure, 200]})

    assert isinstance(reader_over(loader).read(f"{SITE}/1"), Ok)
    assert loader.requests == [ROBOTS, f"{SITE}/1", f"{SITE}/1"]
    assert loader.gaps() == [3, 3]


def test_a_second_failure_is_final_but_not_remembered() -> None:
    loader = ScriptedLoader(answers={f"{SITE}/1": [TIMEOUT, TIMEOUT, 200]})
    reader = reader_over(loader)

    assert failure_of(reader.read(f"{SITE}/1")) == TIMEOUT
    assert loader.requests.count(f"{SITE}/1") == 2
    assert isinstance(reader.read(f"{SITE}/1"), Ok)


def test_an_unreadable_page_is_not_retried() -> None:
    loader = ScriptedLoader(answers={f"{SITE}/1": [UNREADABLE, 200]})

    assert failure_of(reader_over(loader).read(f"{SITE}/1")) == UNREADABLE
    assert loader.requests.count(f"{SITE}/1") == 1


@pytest.mark.parametrize("status", [400, 403, 429, 500, 503])
def test_an_http_error_is_a_failed_read_without_retry(status: int) -> None:
    loader = ScriptedLoader(answers={f"{SITE}/1": [status, 200]})
    reader = reader_over(loader)

    failure = failure_of(reader.read(f"{SITE}/1"))

    assert failure.kind is FailureKind.UNREACHABLE
    assert str(status) in failure.detail
    assert loader.requests.count(f"{SITE}/1") == 1
    assert isinstance(reader.read(f"{SITE}/1"), Ok)


@pytest.mark.parametrize("status", [404, 410])
def test_a_gone_page_is_handed_to_the_connector(status: int) -> None:
    result = reader_over(ScriptedLoader(answers={f"{SITE}/1": [status]})).read(f"{SITE}/1")

    assert isinstance(result, Ok)
    assert result.value.status == status


def test_robots_with_a_server_error_blocks_every_read_without_another_request() -> None:
    loader = ScriptedLoader()
    loader.robots = [RobotsAnswer(503, "")]
    reader = reader_over(loader)

    kinds = [failure_of(reader.read(f"{SITE}/{number}")).kind for number in range(3)]

    assert kinds == [FailureKind.UNREACHABLE] * 3
    assert loader.requests == [ROBOTS]


def test_robots_without_an_answer_is_retried_once_then_blocks_every_read() -> None:
    loader = ScriptedLoader()
    loader.robots = [UNREACHABLE]
    reader = reader_over(loader)

    failures = [failure_of(reader.read(f"{SITE}/{number}")) for number in range(3)]

    assert failures == [UNREACHABLE] * 3
    assert loader.requests == [ROBOTS, ROBOTS]
    assert loader.gaps() == [3]


@pytest.mark.parametrize(("delay", "wait"), [(1, 3), (10, 10), (60, 60)])
def test_a_longer_crawl_delay_is_respected(delay: int, wait: int) -> None:
    loader = ScriptedLoader(f"User-agent: *\nCrawl-delay: {delay}\n")
    reader = reader_over(loader)

    reader.read(f"{SITE}/1")
    reader.read(f"{SITE}/2")

    assert loader.gaps() == [wait, wait]


@pytest.mark.parametrize("delay", ["60.5", "86400", "1e300", "inf"])
def test_too_long_a_crawl_delay_blocks_every_read_and_leaves_the_pace_alone(delay: str) -> None:
    loader = ScriptedLoader(f"User-agent: *\nCrawl-delay: {delay}\n")
    pacer = loader.pacer()
    refused_run = PolitePageReader(loader, pacer)

    kinds = [failure_of(refused_run.read(f"{SITE}/{number}")).kind for number in range(3)]

    assert kinds == [FailureKind.DISALLOWED] * 3
    assert loader.requests == [ROBOTS]

    loader.robots = [RobotsAnswer(200, "")]
    next_run = PolitePageReader(loader, pacer)
    assert all(isinstance(next_run.read(f"{SITE}/{number}"), Ok) for number in range(2))
    assert loader.gaps() == [3, 3, 3]


def test_a_redirect_to_a_site_with_too_long_a_delay_fails_only_that_read() -> None:
    other = "https://other.example"
    loader = ScriptedLoader(
        answers={f"{SITE}/1": [f"{other}/1"]},
        robots_elsewhere={f"{other}/robots.txt": "User-agent: *\nCrawl-delay: 86400\n"},
    )
    reader = reader_over(loader)

    assert failure_of(reader.read(f"{SITE}/1")).kind is FailureKind.DISALLOWED
    assert isinstance(reader.read(f"{SITE}/2"), Ok)
    assert loader.requests == [ROBOTS, f"{SITE}/1", f"{other}/robots.txt", f"{SITE}/2"]
    assert loader.gaps() == [3, 3, 3]


@pytest.mark.parametrize("url", ["file:///etc/passwd", "about:blank", "/product/1"])
def test_only_web_addresses_are_read(url: str) -> None:
    loader = ScriptedLoader()

    assert failure_of(reader_over(loader).read(url)).kind is FailureKind.UNREADABLE
    assert loader.requests == []


def test_robots_is_checked_per_origin() -> None:
    loader = ScriptedLoader()
    reader = reader_over(loader)

    reader.read(f"{SITE}/1")
    reader.read("https://shop.example:8443/1")

    assert loader.requests == [
        ROBOTS,
        f"{SITE}/1",
        "https://shop.example:8443/robots.txt",
        "https://shop.example:8443/1",
    ]


def test_the_wait_between_runs_uses_real_intervals_from_settings() -> None:
    loader = ScriptedLoader()
    pacer = PagePacer(timedelta(seconds=5), monotonic=lambda: loader.now, sleep=loader.sleep)

    PolitePageReader(loader, pacer).read(f"{SITE}/1")
    PolitePageReader(loader, pacer).read(f"{SITE}/2")

    assert loader.gaps() == [5, 5, 5]


class CheckingLoader(ScriptedLoader):
    """Shows a human check at the given pages, with the status and the address of their scripted answers."""

    def __init__(self, *checked_urls: str, robots: str = "", answers: dict[str, list[Answer]] | None = None) -> None:
        super().__init__(robots, answers)
        self.checked_urls = checked_urls

    def load(self, url: str, wait_for: str | None) -> Result[LoadedPage, ConnectorFailure]:
        page = super().load(url, wait_for)
        if url not in self.checked_urls:
            return page
        return page.map(lambda loaded: replace(loaded, html=mercado_livre_page("verification")))


@pytest.mark.parametrize("status", [200, 403, 404, 429, 503])
def test_a_human_check_is_recognized_with_any_status_and_not_retried(status: int) -> None:
    loader = CheckingLoader(f"{SITE}/1", answers={f"{SITE}/1": [status]})

    assert failure_of(reader_over(loader).read(f"{SITE}/1")).kind is FailureKind.HUMAN_CHECK
    assert loader.requests == [ROBOTS, f"{SITE}/1"]


@pytest.mark.parametrize("final_url", [f"{SITE}/captcha/v2", "https://check.example/captcha"])
def test_a_check_at_an_address_robots_forbids_is_still_a_check(final_url: str) -> None:
    robots = "User-agent: *\nDisallow: /captcha\n"
    loader = ScriptedLoader(robots, {f"{SITE}/1": [final_url]}, {"https://check.example/robots.txt": robots})

    assert failure_of(reader_over(loader).read(f"{SITE}/1")).kind is FailureKind.HUMAN_CHECK
    assert loader.requests == [ROBOTS, f"{SITE}/1"]


def test_the_detail_of_a_check_names_the_address_without_its_query_or_any_page_text() -> None:
    url = f"{SITE}/search?q=private&session=42"
    loader = CheckingLoader(url, answers={url: [f"{SITE}/gz/account-verification?go=secret"]})

    detail = failure_of(reader_over(loader).read(f"{url}#top")).detail

    assert f"{SITE}/search " in detail
    for text in ("?", "private", "42", "secret", "#", "robô", "Verificação"):
        assert text not in detail


def test_a_check_is_not_remembered_as_the_page() -> None:
    loader = CheckingLoader(f"{SITE}/1")
    reader = reader_over(loader)
    reader.read(f"{SITE}/1")
    loader.checked_urls = ()

    assert isinstance(reader.read(f"{SITE}/1"), Ok)


def test_robots_answered_with_an_error_and_a_check_page_restricts_nothing() -> None:
    loader = ScriptedLoader()
    loader.robots = [RobotsAnswer(403, mercado_livre_page("verification"))]

    assert isinstance(reader_over(loader).read(f"{SITE}/1"), Ok)
