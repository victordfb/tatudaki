import logging
import threading
from collections.abc import Callable
from typing import Literal

from cava.desktop.browser_port import BrowserInstaller, Failed, Installed, InstallOutcome
from cava.desktop.dispatcher import Dispatcher
from cava.desktop.messages import BROWSER_STATE, UNEXPECTED_ERROR

type BrowserState = Literal["pending", "downloading", "done", "failed"]

_logger = logging.getLogger("cava.desktop")


class BrowserSetupViewModel:
    """The Chromium download, shared by the first-run wizard and the Settings screen."""

    def __init__(self, installer: BrowserInstaller, dispatcher: Dispatcher) -> None:
        self._installer = installer
        self._dispatcher = dispatcher
        self._cancel = threading.Event()
        self._listeners: list[Callable[[], None]] = []
        self.progress = ""
        self.failure: str | None = None
        self.state: BrowserState = "done" if installer.is_installed() else "pending"

    def add_listener(self, listener: Callable[[], None]) -> None:
        self._listeners.append(listener)

    @property
    def text(self) -> str:
        if self.state == "failed":
            return BROWSER_STATE["failed"].format(reason=self.failure)
        return BROWSER_STATE[self.state]

    def start(self) -> None:
        """Downloads once: with Chromium already there no process starts."""
        if self.state == "downloading":
            return
        if self._installer.is_installed():
            self._set("done")
            return
        self._cancel = threading.Event()
        self.progress = ""
        self.failure = None
        self._set("downloading")
        cancel = self._cancel
        self._dispatcher.run_in_background(lambda: self._work(cancel), self._finish)

    def cancel(self) -> None:
        self._cancel.set()

    def _work(self, cancel: threading.Event) -> InstallOutcome:
        try:
            return self._installer.install(self._on_progress, cancel)
        except Exception:
            _logger.exception("The browser download raised")
            return Failed(UNEXPECTED_ERROR)

    def _on_progress(self, line: str) -> None:
        self.progress = line

    def _finish(self, outcome: InstallOutcome) -> None:
        match outcome:
            case Installed():
                self._set("done")
            case Failed(reason):
                self.failure = reason
                self._set("failed")

    def _set(self, state: BrowserState) -> None:
        self.state = state
        for listener in self._listeners:
            listener()
