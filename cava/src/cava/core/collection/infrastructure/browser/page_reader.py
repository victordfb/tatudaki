from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.shared_kernel.result import Result


@dataclass(frozen=True, slots=True)
class LoadedPage:
    requested_url: str
    final_url: str  # after redirects
    status: int
    html: str
    loaded_at: datetime


class PageReader(Protocol):
    """How connectors read pages; politeness is already taken care of behind it."""

    def read(self, url: str, wait_for: str | None = None) -> Result[LoadedPage, ConnectorFailure]:
        """The page once `wait_for` (a CSS selector) is on it. A 404 or 410 page is an answer: the listing is gone."""
        ...
