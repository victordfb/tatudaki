from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol

from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.infrastructure.browser.calculator_script import ScriptStep
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.shared_kernel.result import Result


@dataclass(frozen=True, slots=True)
class RobotsAnswer:
    status: int
    body: str


class ScriptSession(Protocol):
    """One throwaway browser context, where the steps of one script run in order."""

    def run(self, step: ScriptStep) -> Result[LoadedPage, ConnectorFailure]:
        """Does the step and returns the page as it is after it; `requested_url` and `final_url` are that page's."""
        ...


class PageLoader(Protocol):
    """One browser session. It loads what it is told to, with no pacing, robots check, retry or cache."""

    @property
    def user_agent(self) -> str: ...

    def load(self, url: str, wait_for: str | None) -> Result[LoadedPage, ConnectorFailure]:
        """Any HTTP status is a loaded page; no answer is a `timeout` or `unreachable` failure."""
        ...

    def fetch_robots(self, robots_url: str) -> Result[RobotsAnswer, ConnectorFailure]: ...

    def open_script_session(self) -> AbstractContextManager[ScriptSession]:
        """A new browser context with no profile, cookies or cart of the person; leaving it closes the context."""
        ...
