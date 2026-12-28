import logging
from pathlib import Path

from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication, QMessageBox

from cava.desktop.messages import ALREADY_RUNNING, APP_TITLE

_logger = logging.getLogger("cava.desktop")
STALE_LOCK_MS = 30_000


class InstanceLock:
    """The lock file of the running Cava; the file of a crashed process is reclaimed once its holder is gone."""

    def __init__(self, lock_file: Path, stale_ms: int = STALE_LOCK_MS) -> None:
        self._lock = QLockFile(str(lock_file))
        self._lock.setStaleLockTime(stale_ms)

    def acquire(self) -> bool:
        return self._lock.tryLock(0)

    def release(self) -> None:
        self._lock.unlock()


def acquire(lock_file: Path, quiet: bool, stale_ms: int = STALE_LOCK_MS) -> InstanceLock | None:
    lock = InstanceLock(lock_file, stale_ms)
    if lock.acquire():
        return lock
    _logger.info("Another Cava is already running; this start exits")
    if not quiet:
        _tell_already_running()
    return None


def _tell_already_running() -> None:
    existing = QApplication.instance()
    application = existing if isinstance(existing, QApplication) else QApplication([])
    QMessageBox.information(None, APP_TITLE, ALREADY_RUNNING)
    application.processEvents()
