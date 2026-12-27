from dataclasses import dataclass
from typing import Protocol

from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.shared_kernel.result import Result


@dataclass(frozen=True, slots=True)
class RobotsAnswer:
    status: int
    body: str


class PageLoader(Protocol):
    """One browser session. It loads what it is told to, with no pacing, robots check, retry or cache."""

    @property
    def user_agent(self) -> str: ...

    def load(self, url: str, wait_for: str | None) -> Result[LoadedPage, ConnectorFailure]:
        """Any HTTP status is a loaded page; no answer is a `timeout` or `unreachable` failure."""
        ...

    def fetch_robots(self, robots_url: str) -> Result[RobotsAnswer, ConnectorFailure]: ...
