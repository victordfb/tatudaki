from collections.abc import Callable
from typing import Protocol


class Dispatcher(Protocol):
    def run_in_background[T](self, work: Callable[[], T], on_done: Callable[[T], None]) -> None:
        """Runs `work` off the UI thread and calls `on_done` with its result on the UI thread; `work` must not raise."""
        ...


class ImmediateDispatcher:
    """Runs everything at once on the calling thread: for tests and for code that has no UI thread."""

    def run_in_background[T](self, work: Callable[[], T], on_done: Callable[[T], None]) -> None:
        on_done(work())
