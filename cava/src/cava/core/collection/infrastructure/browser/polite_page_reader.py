from collections.abc import Callable
from dataclasses import replace
from http import HTTPStatus
from urllib.parse import urldefrag, urlsplit, urlunsplit

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.infrastructure.browser.calculator_script import (
    CalculatorScript,
    Click,
    Fill,
    OpenPage,
    ScriptStep,
    WaitFor,
)
from cava.core.collection.infrastructure.browser.page_loader import PageLoader, ScriptSession
from cava.core.collection.infrastructure.browser.page_pacer import PagePacer
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.browser.robots_policy import RobotsPolicy
from cava.core.collection.infrastructure.human_check import asks_for_human_check
from cava.core.shared_kernel.result import Err, Ok, Result

_GONE_STATUSES = frozenset({HTTPStatus.NOT_FOUND, HTTPStatus.GONE})
_RETRIED_FAILURES = frozenset({FailureKind.TIMEOUT, FailureKind.UNREACHABLE})


class PolitePageReader:
    """The `PageReader` of one run of one source (BR-COL-7).

    It remembers the run's pages and robots.txt files, so it must not outlive the run: a price read again
    from memory would look freshly seen. The pacer does outlive it, because the wait also applies between runs.
    """

    def __init__(self, loader: PageLoader, pacer: PagePacer) -> None:
        self._loader = loader
        self._pacer = pacer
        self._page_by_request: dict[tuple[str, str | None], LoadedPage] = {}  # by address and `wait_for`
        self._policy_by_origin: dict[str, Result[RobotsPolicy, ConnectorFailure]] = {}

    def read(self, url: str, wait_for: str | None = None) -> Result[LoadedPage, ConnectorFailure]:
        address = urldefrag(url).url
        known_page = self._page_by_request.get((address, wait_for))
        if known_page is not None:
            return Ok(known_page)
        result = (
            self._require_allowed(address)
            .and_then(lambda _: self._paced(lambda: self._loader.load(address, wait_for)))
            # First, because a check often comes as an HTTP error or at an address robots.txt forbids.
            .and_then(_require_no_human_check)
            .and_then(_require_readable_status)
            .and_then(self._require_allowed_destination)
        )
        if isinstance(result, Ok):
            self._page_by_request[address, wait_for] = result.value
        return result

    def run(self, script: CalculatorScript) -> Result[LoadedPage, ConnectorFailure]:
        """Never cached: what a step shows depends on the steps before it."""
        with self._loader.open_script_session() as session:
            page: LoadedPage | None = None
            for step in script.steps:
                answer = self._run_step(session, step)
                if isinstance(answer, Err):
                    return answer
                page = answer.value
        if page is None:
            raise AssertionError("a script has at least one step")
        return Ok(page)

    def _run_step(self, session: ScriptSession, step: ScriptStep) -> Result[LoadedPage, ConnectorFailure]:
        match step:
            case OpenPage(url):
                address = urldefrag(url).url
                step_to_run: ScriptStep = replace(step, url=address)
                answer = self._require_allowed(address).and_then(
                    lambda _: self._paced(lambda: session.run(step_to_run))
                )
            case Click():
                # Not retried: a second click on a button could add the product twice.
                answer = self._load_in_turn(lambda: session.run(step))
            case Fill() | WaitFor():
                answer = session.run(step)
        return (
            answer.and_then(_require_no_human_check)
            .and_then(_require_readable_status)
            .and_then(lambda page: self._require_allowed(page.final_url).map(lambda _: page))
        )

    def _require_allowed_destination(self, page: LoadedPage) -> Result[LoadedPage, ConnectorFailure]:
        if page.final_url == page.requested_url:
            return Ok(page)
        return self._require_allowed(page.final_url).map(lambda _: page)

    def _require_allowed(self, url: str) -> Result[None, ConnectorFailure]:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            return Err(ConnectorFailure(FailureKind.UNREADABLE, f"{url} is not a web address"))

        def check(policy: RobotsPolicy) -> Result[None, ConnectorFailure]:
            if policy.allows(url):
                return Ok(None)
            return Err(ConnectorFailure(FailureKind.DISALLOWED, f"robots.txt does not allow {url}"))

        return self._policy_of(f"{parts.scheme}://{parts.netloc}").and_then(check)

    def _policy_of(self, origin: str) -> Result[RobotsPolicy, ConnectorFailure]:
        """Fetched once per run, a failure included: a site whose robots.txt cannot be read or asks for too
        long a delay is left alone."""
        known_policy = self._policy_by_origin.get(origin)
        if known_policy is not None:
            return known_policy
        policy = self._paced(lambda: self._loader.fetch_robots(f"{origin}/robots.txt")).and_then(
            lambda answer: RobotsPolicy.from_answer(answer, self._loader.user_agent)
        )
        if isinstance(policy, Ok) and policy.value.crawl_delay is not None:
            self._pacer.slow_down_to(policy.value.crawl_delay)
        self._policy_by_origin[origin] = policy
        return policy

    def _paced[T](self, load: Callable[[], Result[T, ConnectorFailure]]) -> Result[T, ConnectorFailure]:
        """Loads at the source's pace, once more when no answer came; an HTTP error is an answer."""
        first = self._load_in_turn(load)
        if isinstance(first, Err) and first.error.kind in _RETRIED_FAILURES:
            return self._load_in_turn(load)
        return first

    def _load_in_turn[T](self, load: Callable[[], Result[T, ConnectorFailure]]) -> Result[T, ConnectorFailure]:
        with self._pacer.page_load():
            return load()


def _require_no_human_check(page: LoadedPage) -> Result[LoadedPage, ConnectorFailure]:
    if not asks_for_human_check(page):
        return Ok(page)
    address = urlunsplit(urlsplit(page.requested_url)._replace(query="", fragment=""))
    return Err(ConnectorFailure(FailureKind.HUMAN_CHECK, f"{address} asked for a human check"))


def _require_readable_status(page: LoadedPage) -> Result[LoadedPage, ConnectorFailure]:
    if page.status < HTTPStatus.BAD_REQUEST or page.status in _GONE_STATUSES:
        return Ok(page)
    return Err(ConnectorFailure(FailureKind.UNREACHABLE, f"{page.requested_url} answered HTTP {page.status}"))
