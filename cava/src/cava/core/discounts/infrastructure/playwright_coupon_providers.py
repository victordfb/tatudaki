import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager

from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.browser.page_pacer import PagePacer
from cava.core.collection.infrastructure.browser.page_reader import PageReader
from cava.core.collection.infrastructure.browser.playwright_page_loader import open_page_loader
from cava.core.collection.infrastructure.browser.polite_page_reader import PolitePageReader
from cava.core.discounts.application.ports.coupon_provider import CouponProvider, CouponProviderInfo
from cava.core.shared_kernel.clock import Clock

type CouponProviderFactory = Callable[[PageReader], CouponProvider]


class PlaywrightCouponProviders:
    """Opens each provider over its own polite browser. Keep one instance while the app is open:
    it holds the pacers, and the wait between pages also applies from one run to the next."""

    def __init__(
        self,
        settings: BrowserSettings,
        clock: Clock,
        factories: Mapping[CouponProviderInfo, CouponProviderFactory],
        *,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._settings = settings
        self._clock = clock
        self._infos = tuple(factories)
        self._factory_by_id = {info.provider_id: factory for info, factory in factories.items()}
        if len(self._factory_by_id) != len(self._infos):
            raise ValueError("two coupon providers have the same id")
        self._pacer_by_id = {
            provider_id: PagePacer(settings.minimum_page_interval, monotonic=monotonic, sleep=sleep)
            for provider_id in self._factory_by_id
        }

    def providers(self) -> tuple[CouponProviderInfo, ...]:
        return self._infos

    @contextmanager
    def open(self, provider_id: str) -> Iterator[CouponProvider]:
        create_provider = self._factory_by_id[provider_id]
        with open_page_loader(self._settings, SourceId(provider_id), self._clock) as loader:
            yield create_provider(PolitePageReader(loader, self._pacer_by_id[provider_id]))
