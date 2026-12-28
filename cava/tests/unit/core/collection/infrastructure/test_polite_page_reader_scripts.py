"""Calculator scripts through the polite reader (R1): robots, human check, pace and retry, with a fake browser."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

import pytest

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.infrastructure.browser.calculator_script import (
    CalculatorScript,
    Click,
    Fill,
    OpenPage,
    ScriptStep,
    WaitFor,
)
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
NO_FIELD = ConnectorFailure(FailureKind.UNREADABLE, "no field")
CHECK = "human check"
type Answer = int | str | ConnectorFailure  # a status, a redirect target (or CHECK), or no answer

SCRIPT = CalculatorScript(
    (
        OpenPage(f"{SITE}/product/1"),
        Fill("input.qty", "2"),
        Click("button.add"),
        OpenPage(f"{SITE}/cart", wait_for="input.cep"),
        Fill("input.cep", "70000001"),
        Click("button.calculate"),
        WaitFor(".result"),
    )
)


class ScriptLoader:
    """A `PageLoader` whose sessions run steps one by one. A step that reaches the site (open, click) takes 1 s of
    fake time; `answers` is by the number of the step run, counting retries from 0."""

    user_agent = "Mozilla/5.0 Chrome/140.0"

    def __init__(self, robots: str = "", answers: dict[int, Answer] | None = None) -> None:
        self.robots = robots
        self.answers = answers or {}
        self.now = 0.0
        self.sessions_opened = 0
        self.sessions_closed = 0
        self.steps_run: list[ScriptStep] = []
        self.requests: list[str] = []
        self.spans: list[tuple[float, float]] = []  # of the steps that reach the site, and of robots.txt
        self.url = ""

    def load(self, url: str, wait_for: str | None) -> Result[LoadedPage, ConnectorFailure]:
        raise AssertionError("scripts never use the plain loader")

    def fetch_robots(self, robots_url: str) -> Result[RobotsAnswer, ConnectorFailure]:
        self.requests.append(robots_url)
        self.take_time()
        return Ok(RobotsAnswer(200, self.robots))

    @contextmanager
    def open_script_session(self) -> Iterator[ScriptSession]:
        self.sessions_opened += 1
        try:
            yield _Session(self)
        finally:
            self.sessions_closed += 1

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def pacer(self) -> PagePacer:
        return PagePacer(monotonic=lambda: self.now, sleep=self.sleep)

    def gaps(self) -> list[float]:
        return [later[0] - earlier[1] for earlier, later in zip(self.spans, self.spans[1:], strict=False)]

    def take_time(self) -> None:
        self.spans.append((self.now, self.now + 1))
        self.now += 1


class _Session:
    def __init__(self, loader: ScriptLoader) -> None:
        self._loader = loader

    def run(self, step: ScriptStep) -> Result[LoadedPage, ConnectorFailure]:
        loader = self._loader
        number = len(loader.steps_run)
        loader.steps_run.append(step)
        if isinstance(step, OpenPage):
            loader.requests.append(step.url)
        if isinstance(step, OpenPage | Click):
            loader.take_time()
        answer = loader.answers.get(number, 200)
        if isinstance(answer, ConnectorFailure):
            return Err(answer)
        requested = step.url if isinstance(step, OpenPage) else loader.url
        final = requested
        status, html = 200, f"<p>{number}</p>"
        if answer == CHECK:
            html = mercado_livre_page("verification")
        elif isinstance(answer, str):
            final = answer
        else:
            status = answer
        loader.url = final
        return Ok(LoadedPage(requested, final, status, html, LOADED_AT))


def reader_over(loader: ScriptLoader) -> PolitePageReader:
    return PolitePageReader(loader, loader.pacer())


def failure_of(result: Result[LoadedPage, ConnectorFailure]) -> ConnectorFailure:
    assert isinstance(result, Err), result
    return result.error


def test_a_script_runs_its_steps_in_order_and_returns_the_page_after_the_last_one() -> None:
    loader = ScriptLoader()

    result = reader_over(loader).run(SCRIPT)

    assert isinstance(result, Ok)
    assert loader.steps_run == list(SCRIPT.steps)
    assert result.value.html == "<p>6</p>"
    assert result.value.final_url == f"{SITE}/cart"


def test_every_opened_address_is_checked_against_robots_and_robots_is_read_once_per_origin() -> None:
    loader = ScriptLoader()

    reader_over(loader).run(SCRIPT)

    assert loader.requests == [ROBOTS, f"{SITE}/product/1", f"{SITE}/cart"]


def test_a_disallowed_address_fails_as_disallowed_and_nothing_else_runs() -> None:
    loader = ScriptLoader("User-agent: *\nDisallow: /product\n")

    result = reader_over(loader).run(SCRIPT)

    assert failure_of(result).kind is FailureKind.DISALLOWED
    assert loader.steps_run == []


def test_a_disallowed_address_in_the_middle_stops_the_steps_after_it() -> None:
    loader = ScriptLoader("User-agent: *\nDisallow: /cart\n")

    result = reader_over(loader).run(SCRIPT)

    assert failure_of(result).kind is FailureKind.DISALLOWED
    assert [type(step) for step in loader.steps_run] == [OpenPage, Fill, Click]


def test_a_redirect_to_a_disallowed_address_fails_the_step_and_stops_the_script() -> None:
    loader = ScriptLoader("User-agent: *\nDisallow: /private\n", answers={0: f"{SITE}/private/1"})

    result = reader_over(loader).run(SCRIPT)

    assert failure_of(result).kind is FailureKind.DISALLOWED
    assert len(loader.steps_run) == 1


@pytest.mark.parametrize("step_number", range(len(SCRIPT.steps)))
def test_a_human_check_after_any_step_fails_as_human_check_and_stops_the_script(step_number: int) -> None:
    loader = ScriptLoader(answers={step_number: CHECK})

    result = reader_over(loader).run(SCRIPT)

    assert failure_of(result).kind is FailureKind.HUMAN_CHECK
    assert len(loader.steps_run) == step_number + 1


def test_a_human_check_is_not_retried() -> None:
    loader = ScriptLoader(answers={0: CHECK})

    reader_over(loader).run(SCRIPT)

    assert loader.requests.count(f"{SITE}/product/1") == 1


def test_two_steps_that_reach_the_site_are_at_least_the_minimum_interval_apart() -> None:
    loader = ScriptLoader()

    reader_over(loader).run(SCRIPT)

    assert loader.gaps()
    assert all(gap >= 3 for gap in loader.gaps())


def test_two_scripts_on_one_source_are_at_least_the_minimum_interval_apart() -> None:
    loader = ScriptLoader()
    pacer = loader.pacer()

    PolitePageReader(loader, pacer).run(SCRIPT)
    PolitePageReader(loader, pacer).run(SCRIPT)

    assert all(gap >= 3 for gap in loader.gaps())
    assert loader.sessions_opened == 2


def test_a_longer_crawl_delay_slows_the_steps_that_reach_the_site() -> None:
    loader = ScriptLoader("User-agent: *\nCrawl-delay: 10\n")

    reader_over(loader).run(SCRIPT)

    assert all(gap >= 10 for gap in loader.gaps()[1:])


@pytest.mark.parametrize("failure", [TIMEOUT, UNREACHABLE])
def test_a_step_that_opens_a_page_is_retried_once_when_no_answer_came(failure: ConnectorFailure) -> None:
    loader = ScriptLoader(answers={0: failure})

    result = reader_over(loader).run(SCRIPT)

    assert isinstance(result, Ok)
    assert loader.requests.count(f"{SITE}/product/1") == 2


def test_a_second_timeout_is_final() -> None:
    loader = ScriptLoader(answers={0: TIMEOUT, 1: TIMEOUT})

    result = reader_over(loader).run(SCRIPT)

    assert failure_of(result) == TIMEOUT
    assert loader.requests.count(f"{SITE}/product/1") == 2
    assert len(loader.steps_run) == 2


@pytest.mark.parametrize("status", [400, 403, 429, 500, 503])
def test_an_http_error_is_never_retried(status: int) -> None:
    loader = ScriptLoader(answers={0: status})

    result = reader_over(loader).run(SCRIPT)

    assert failure_of(result).kind is FailureKind.UNREACHABLE
    assert str(status) in failure_of(result).detail
    assert loader.requests.count(f"{SITE}/product/1") == 1


@pytest.mark.parametrize("status", [404, 410])
def test_a_gone_page_in_a_script_is_still_a_page(status: int) -> None:
    loader = ScriptLoader(answers={6: status})

    result = reader_over(loader).run(SCRIPT)

    assert isinstance(result, Ok)
    assert result.value.status == status


def test_a_click_is_never_repeated_because_it_could_add_the_product_twice() -> None:
    loader = ScriptLoader(answers={2: TIMEOUT})

    result = reader_over(loader).run(SCRIPT)

    assert failure_of(result) == TIMEOUT
    assert [step for step in loader.steps_run if isinstance(step, Click)] == [Click("button.add")]


def test_a_failed_fill_or_wait_is_passed_on_as_it_is() -> None:
    fill_failed = ScriptLoader(answers={1: NO_FIELD})
    wait_failed = ScriptLoader(answers={6: TIMEOUT})

    assert failure_of(reader_over(fill_failed).run(SCRIPT)) == NO_FIELD
    assert failure_of(reader_over(wait_failed).run(SCRIPT)) == TIMEOUT
    assert len(fill_failed.steps_run) == 2
    assert len(wait_failed.steps_run) == 7


@pytest.mark.parametrize("answers", [{}, {0: TIMEOUT, 1: TIMEOUT}, {3: CHECK}, {2: 500}])
def test_the_session_is_closed_however_the_script_ends(answers: dict[int, Answer]) -> None:
    loader = ScriptLoader(answers=answers)

    reader_over(loader).run(SCRIPT)

    assert (loader.sessions_opened, loader.sessions_closed) == (1, 1)


def test_a_disallowed_script_still_closes_its_session() -> None:
    loader = ScriptLoader("User-agent: *\nDisallow: /\n")

    reader_over(loader).run(SCRIPT)

    assert loader.sessions_opened == loader.sessions_closed


def test_a_script_is_never_cached_and_each_run_has_its_own_session() -> None:
    loader = ScriptLoader()
    reader = reader_over(loader)

    first = reader.run(SCRIPT)
    second = reader.run(SCRIPT)

    assert isinstance(first, Ok)
    assert isinstance(second, Ok)
    assert loader.sessions_opened == 2
    assert len(loader.steps_run) == 2 * len(SCRIPT.steps)


def test_the_address_fragment_is_dropped_before_the_step_reaches_the_browser() -> None:
    loader = ScriptLoader()
    script = CalculatorScript((OpenPage(f"{SITE}/product/1#reviews"), WaitFor(".price")))

    reader_over(loader).run(script)

    assert loader.steps_run[0] == OpenPage(f"{SITE}/product/1")


@pytest.mark.parametrize("url", ["file:///etc/passwd", "about:blank", "/cart", "javascript:alert(1)"])
def test_only_web_addresses_can_be_opened_by_a_script(url: str) -> None:
    with pytest.raises(ValueError, match="http"):
        OpenPage(url)


@pytest.mark.parametrize("steps", [(), (Click("button"),), (WaitFor(".a"),)])
def test_a_script_starts_by_opening_a_page(steps: tuple[ScriptStep, ...]) -> None:
    with pytest.raises(ValueError, match="opening a page"):
        CalculatorScript(steps)
