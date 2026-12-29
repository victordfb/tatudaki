import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from cava.desktop.messages import CLOSED_IN_TRAY, SCHEDULER_FAILED
from cava.desktop.qt.main_window import MainWindow
from cava.desktop.qt.qt_dispatcher import QtDispatcher
from cava.desktop.qt.screens import ScreenContext, default_screens
from cava.desktop.qt.tray import Tray, make_icon, tray_available
from cava.desktop.runtime import DesktopRuntime

_logger = logging.getLogger("cava.desktop")
WAIT_FOR_WORKERS_MS = 10000


class AppShell:
    """The window, the tray and the scheduler lifetime: the scheduler starts once and "Sair" stops it once."""

    def __init__(self, runtime: DesktopRuntime, application: QApplication, with_tray: bool | None = None) -> None:
        self.runtime = runtime
        self.application = application
        application.setQuitOnLastWindowClosed(False)
        self.dispatcher = QtDispatcher()
        icon = make_icon()
        has_tray = tray_available() if with_tray is None else with_tray
        context = ScreenContext(runtime, self.dispatcher)
        self.window = MainWindow(
            default_screens(runtime.settings is not None),
            context,
            tray_available=has_tray,
            icon=icon,
            on_quit=self.quit,
        )
        self.tray: Tray | None = Tray(icon, self.open_window, self.quit) if has_tray else None
        self._started = False
        self._stopped = False
        self._told_about_tray = False
        self.window.closed_to_tray.connect(self._closed_to_tray)
        application.aboutToQuit.connect(self.shutdown)
        application.commitDataRequest.connect(self.session_ending, Qt.ConnectionType.DirectConnection)

    def start(self, show_window: bool = True) -> None:
        if self._started:
            return
        self._started = True
        if self.tray is not None:
            self.tray.show()
        try:
            self.runtime.scheduler.start()
        except Exception:
            _logger.exception("The scheduler could not start")
            self.window.add_banner_text(SCHEDULER_FAILED)
        if show_window or self.tray is None:
            self.window.show()

    def open_window(self) -> None:
        self.window.show_and_raise()

    def quit(self) -> None:
        self.shutdown()
        self.window.allow_exit()
        self.application.quit()

    def session_ending(self, *_manager: object) -> None:
        """Logoff or shutdown: a window that ignores its close would cancel the end of the session."""
        self.window.allow_exit()
        self.shutdown()

    def shutdown(self) -> None:
        if self._stopped or not self._started:
            return
        self._stopped = True
        try:
            self.runtime.scheduler.stop()
        except Exception:
            _logger.exception("The scheduler did not stop cleanly")
        self.dispatcher.wait_for_done(WAIT_FOR_WORKERS_MS)
        if self.tray is not None:
            self.tray.hide()

    def _closed_to_tray(self) -> None:
        if self.tray is not None and not self._told_about_tray:
            self._told_about_tray = True
            self.tray.notify(CLOSED_IN_TRAY)


def run(runtime: DesktopRuntime) -> int:
    existing = QApplication.instance()
    application = existing if isinstance(existing, QApplication) else QApplication([])
    shell = AppShell(runtime, application)
    shell.start(show_window=not runtime.start_in_background)
    exit_code = application.exec()
    shell.shutdown()
    return exit_code


def check(runtime: DesktopRuntime) -> None:
    """The smoke test: the shell is built offscreen without a tray and discarded; nothing starts."""
    existing = QApplication.instance()
    application = existing if isinstance(existing, QApplication) else QApplication([])
    shell = AppShell(runtime, application, with_tray=False)
    shell.window.deleteLater()
    shell.dispatcher.wait_for_done(1000)
