from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from cava.core.collection.infrastructure.browser.page_pacer import MINIMUM_PAGE_INTERVAL, require_polite_interval


@dataclass(frozen=True, slots=True)
class BrowserSettings:
    profiles_directory: Path  # holds one browser profile folder per source
    headless: bool = True
    navigation_timeout: timedelta = timedelta(seconds=30)
    minimum_page_interval: timedelta = MINIMUM_PAGE_INTERVAL

    def __post_init__(self) -> None:
        require_polite_interval(self.minimum_page_interval)
        if self.navigation_timeout <= timedelta(0):  # Playwright reads 0 as "wait forever"
            raise ValueError(f"the navigation timeout must be positive, got {self.navigation_timeout}")
