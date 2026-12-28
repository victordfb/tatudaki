import logging
from collections.abc import Callable

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot

_logger = logging.getLogger("cava.desktop")


class _Task(QRunnable):
    def __init__(self, work: Callable[[], object], deliver: Callable[[object], None]) -> None:
        super().__init__()
        self._work = work
        self._deliver = deliver

    def run(self) -> None:
        try:
            result = self._work()
        except Exception:
            _logger.exception("A background task raised; its result is lost")
            return
        self._deliver(result)


class QtDispatcher(QObject):
    """Runs work on a `QThreadPool`; the result returns on this object's own thread through a queued signal."""

    _delivered = Signal(object, object)

    def __init__(self, pool: QThreadPool | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.pool = pool if pool is not None else QThreadPool(self)
        self._delivered.connect(self._call_back, Qt.ConnectionType.QueuedConnection)

    def run_in_background[T](self, work: Callable[[], T], on_done: Callable[[T], None]) -> None:
        def deliver(result: object) -> None:
            self._delivered.emit(on_done, result)

        self.pool.start(_Task(work, deliver))

    @Slot(object, object)
    def _call_back(self, on_done: Callable[[object], None], result: object) -> None:
        try:
            on_done(result)
        except Exception:
            _logger.exception("A background result could not be shown")

    def wait_for_done(self, milliseconds: int = 10000) -> bool:
        return self.pool.waitForDone(milliseconds)
