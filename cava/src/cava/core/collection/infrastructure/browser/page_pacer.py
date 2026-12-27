import math
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta

MINIMUM_PAGE_INTERVAL = timedelta(seconds=3)  # BR-COL-7: a floor that configuration can only raise


def require_polite_interval(interval: timedelta) -> None:
    if interval < MINIMUM_PAGE_INTERVAL:
        raise ValueError(
            f"pages of one source are read at least {MINIMUM_PAGE_INTERVAL.total_seconds():g} s apart, "
            f"got {interval.total_seconds():g} s"
        )


class PagePacer:
    """Lets one page of a source load at a time, each starting a full interval after the previous one ended."""

    def __init__(
        self,
        interval: timedelta = MINIMUM_PAGE_INTERVAL,
        *,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        require_polite_interval(interval)
        self._interval_seconds = interval.total_seconds()
        self._monotonic = monotonic
        self._sleep = sleep
        self._lock = threading.Lock()
        self._next_load_at = -math.inf

    def slow_down_to(self, interval: timedelta) -> None:
        """Raises the interval for the rest of the pacer's life; a shorter one changes nothing."""
        with self._lock:
            added_seconds = interval.total_seconds() - self._interval_seconds
            if added_seconds > 0:
                self._interval_seconds += added_seconds
                self._next_load_at += added_seconds

    @contextmanager
    def page_load(self) -> Iterator[None]:
        """Waits for the source's turn, then holds it while the block loads the page; a failed load counts too."""
        with self._lock:
            while (remaining := self._next_load_at - self._monotonic()) > 0:  # sleep may return early
                self._sleep(remaining)
            try:
                yield
            finally:
                self._next_load_at = self._monotonic() + self._interval_seconds
