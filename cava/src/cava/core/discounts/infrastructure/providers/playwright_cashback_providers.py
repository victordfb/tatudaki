import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass

from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.browser.page_pacer import PagePacer
from cava.core.collection.infrastructure.browser.page_reader import PageReader
from cava.core.collection.infrastructure.browser.playwright_page_loader import open_page_loader
from cava.core.collection.infrastructure.browser.polite_page_reader import PolitePageReader
from cava.core.discounts.application.ports.cashback_providers import CashbackProvider
from cava.core.shared_kernel.clock import Clock

type CashbackProviderFactory = Callable[[PageReader], CashbackProvider]


@dataclass(frozen=True, slots=True)
class CashbackPortal:
    name: str
    profile_id: SourceId  # names the portal's browser profile folder
    factory: CashbackProviderFactory


class PlaywrightCashbackProviders:
    """Opens each portal's provider over its own polite browser. Keep one instance while the app is open:
    it holds the pacers, and the wait between pages also applies from one run to the next."""

    def __init__(
        self,
        settings: BrowserSettings,
        clock: Clock,
        portals: tuple[CashbackPortal, ...],
        *,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._settings = settings
        self._clock = clock
        self._portal_by_name: Mapping[str, CashbackPortal] = {portal.name: portal for portal in portals}
        if len(self._portal_by_name) != len(portals):
            raise ValueError("two cashback portals have the same name")
        self._pacer_by_name = {
            name: PagePacer(settings.minimum_page_interval, monotonic=monotonic, sleep=sleep)
            for name in self._portal_by_name
        }

    def names(self) -> tuple[str, ...]:
        return tuple(self._portal_by_name)

    @contextmanager
    def open(self, name: str) -> Iterator[CashbackProvider]:
        portal = self._portal_by_name[name]
        with open_page_loader(self._settings, portal.profile_id, self._clock) as loader:
            yield portal.factory(PolitePageReader(loader, self._pacer_by_name[name]))
