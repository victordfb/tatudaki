import logging
import threading
from collections.abc import Callable
from typing import Protocol
from uuid import UUID

_logger = logging.getLogger(__name__)


class _Startable(Protocol):
    def start(self) -> None: ...


def _daemon_thread(work: Callable[[], None], name: str) -> _Startable:
    return threading.Thread(target=work, name=name, daemon=True)


class ThreadedRunLauncher:
    """Each run gets a thread of its own, so the ticker can still record a skipped slot while it works (D13)."""

    def __init__(
        self,
        execute: Callable[[UUID], object],
        thread_factory: Callable[[Callable[[], None], str], _Startable] = _daemon_thread,
    ) -> None:
        self._execute = execute
        self._thread_factory = thread_factory

    def launch(self, run_id: UUID) -> None:
        self._thread_factory(lambda: self._work(run_id), f"monitoring-run-{run_id}").start()

    def _work(self, run_id: UUID) -> None:
        try:
            self._execute(run_id)
        except Exception:
            _logger.exception("The monitoring run %s ended with an error", run_id)
