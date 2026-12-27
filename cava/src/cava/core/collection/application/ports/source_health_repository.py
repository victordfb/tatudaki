from typing import Protocol

from cava.core.collection.domain.source import SourceId
from cava.core.collection.domain.source_health import SourceHealth


class SourceHealthRepository(Protocol):
    """The latest health of each source; its last run must already be stored."""

    def get(self, source_id: SourceId) -> SourceHealth | None: ...

    def save(self, health: SourceHealth) -> None:
        """Replaces what was stored for the source."""
        ...

    def list_all(self) -> tuple[SourceHealth, ...]:
        """By source id."""
        ...
