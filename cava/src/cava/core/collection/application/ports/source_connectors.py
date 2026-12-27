from contextlib import AbstractContextManager
from typing import Protocol

from cava.core.collection.application.ports.source_connector import SourceConnector
from cava.core.collection.domain.source import Source, SourceId


class SourceConnectors(Protocol):
    def sources(self) -> tuple[Source, ...]:
        """Every registered source, in registration order."""
        ...

    def open(self, source_id: SourceId) -> AbstractContextManager[SourceConnector]:
        """The source's connector for one run; leaving the context releases what it holds, such as a browser."""
        ...
