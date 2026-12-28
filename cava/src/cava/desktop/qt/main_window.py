from collections.abc import Callable, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent, QIcon
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from cava.desktop.messages import APP_TITLE, BROWSER_BANNER, TRAY_QUIT
from cava.desktop.qt.screens import Screen, ScreenContext


class MainWindow(QMainWindow):
    """A sidebar and a stack of screens; closing it hides it to the tray, or minimizes it where there is none."""

    closed_to_tray = Signal()

    def __init__(
        self,
        screens: Sequence[Screen],
        context: ScreenContext,
        tray_available: bool,
        icon: QIcon | None = None,
        on_quit: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        if icon is not None:
            self.setWindowIcon(icon)
        self._tray_available = tray_available
        self._exiting = False
        self._ids = [screen.id for screen in screens]
        lines = list(context.runtime.settings_problems)
        if not context.runtime.browser_installed:
            lines.append(BROWSER_BANNER)
        self.banner = QLabel("\n".join(lines))
        self.banner.setWordWrap(True)
        self.banner.setStyleSheet("background: #fff3cd; padding: 6px")
        self.banner.setVisible(bool(lines))
        self.sidebar = QListWidget()
        self.sidebar.setMaximumWidth(180)
        self.stack = QStackedWidget()
        self.widgets: dict[str, QWidget] = {}
        context.navigate = self.show_screen
        for screen in screens:
            self.sidebar.addItem(screen.title)
            widget = screen.create(context)
            self.widgets[screen.id] = widget
            self.stack.addWidget(widget)
        side = QVBoxLayout()
        side.addWidget(self.sidebar, 1)
        self.quit_button: QPushButton | None = None
        if not tray_available and on_quit is not None:
            self.quit_button = QPushButton(TRAY_QUIT)
            self.quit_button.clicked.connect(lambda _checked=False: on_quit())
            side.addWidget(self.quit_button)
        body = QHBoxLayout()
        body.addLayout(side)
        body.addWidget(self.stack, 1)
        root = QWidget()
        column = QVBoxLayout(root)
        column.addWidget(self.banner)
        column.addLayout(body, 1)
        self.setCentralWidget(root)
        self.sidebar.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.sidebar.setCurrentRow(0)
        self.resize(1000, 700)

    def show_screen(self, screen_id: str) -> None:
        self.sidebar.setCurrentRow(self._ids.index(screen_id))

    def current_screen_id(self) -> str:
        return self._ids[self.stack.currentIndex()]

    def show_and_raise(self) -> None:
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def allow_exit(self) -> None:
        self._exiting = True

    def add_banner_text(self, text: str) -> None:
        current = self.banner.text()
        self.banner.setText(f"{current}\n{text}" if current else text)
        self.banner.show()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        if self._exiting:
            event.accept()
            return
        event.ignore()
        if self._tray_available:
            self.hide()
            self.closed_to_tray.emit()
        else:
            self.showMinimized()
