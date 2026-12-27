import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager

from cava.core.collection.application.ports.source_connector import SourceConnector
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.browser.page_pacer import PagePacer
from cava.core.collection.infrastructure.browser.page_reader import PageReader
from cava.core.collection.infrastructure.browser.playwright_page_loader import open_page_loader
from cava.core.collection.infrastructure.browser.polite_page_reader import PolitePageReader
from cava.core.shared_kernel.clock import Clock

type ConnectorFactory = Callable[[PageReader], SourceConnector]


class PlaywrightSourceConnectors:
    """Opens each source's connector over its own polite browser. Keep one instance while the app is open:
    it holds the pacers, and the wait between pages also applies from one run to the next."""

    def __init__(
        self,
        settings: BrowserSettings,
        clock: Clock,
        factories: Mapping[Source, ConnectorFactory],
        *,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._settings = settings
        self._clock = clock
        self._sources = tuple(factories)
        self._factory_by_id = {source.source_id: factory for source, factory in factories.items()}
        if len(self._factory_by_id) != len(self._sources):
            raise ValueError("two sources have the same id")
        self._pacer_by_id = {
            source_id: PagePacer(settings.minimum_page_interval, monotonic=monotonic, sleep=sleep)
            for source_id in self._factory_by_id
        }

    def sources(self) -> tuple[Source, ...]:
        return self._sources

    @contextmanager
    def open(self, source_id: SourceId) -> Iterator[SourceConnector]:
        create_connector = self._factory_by_id[source_id]
        with open_page_loader(self._settings, source_id, self._clock) as loader:
            yield create_connector(PolitePageReader(loader, self._pacer_by_id[source_id]))
