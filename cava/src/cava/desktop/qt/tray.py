from collections.abc import Callable

from PySide6.QtCore import QObject, QPointF, Qt
from PySide6.QtGui import QAction, QBrush, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from cava.desktop.messages import APP_TITLE, TRAY_OPEN, TRAY_QUIT


def draw_icon_pixmap(size: int = 64) -> QPixmap:
    """The green "C" disc, drawn at any size so no resource file is needed (also used to generate the .ico)."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QBrush(QColor("#1f6f43")))
    painter.setPen(Qt.PenStyle.NoPen)
    half = size / 2
    painter.drawEllipse(QPointF(half, half), size * 30 / 64, size * 30 / 64)
    painter.setPen(QColor("#ffffff"))
    font = QFont()
    font.setBold(True)
    font.setPixelSize(round(size * 40 / 64))
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "C")
    painter.end()
    return pixmap


def make_icon() -> QIcon:
    return QIcon(draw_icon_pixmap(64))


def tray_available() -> bool:
    return QSystemTrayIcon.isSystemTrayAvailable()


class Tray(QObject):
    """The tray icon with the two entries "Abrir Cava" and "Sair"; a click on the icon opens the window."""

    def __init__(self, icon: QIcon, on_open: Callable[[], None], on_quit: Callable[[], None]) -> None:
        super().__init__()
        self.icon = QSystemTrayIcon(icon, self)
        self.icon.setToolTip(APP_TITLE)
        self.menu = QMenu()
        self.open_action = QAction(TRAY_OPEN, self.menu)
        self.quit_action = QAction(TRAY_QUIT, self.menu)
        self.menu.addAction(self.open_action)
        self.menu.addAction(self.quit_action)
        self.icon.setContextMenu(self.menu)
        self._on_open = on_open
        self.open_action.triggered.connect(lambda _checked=False: on_open())
        self.quit_action.triggered.connect(lambda _checked=False: on_quit())
        self.icon.activated.connect(self._activated)

    def _activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self._on_open()

    def show(self) -> None:
        self.icon.show()

    def hide(self) -> None:
        self.icon.hide()

    def notify(self, text: str) -> None:
        self.icon.showMessage(APP_TITLE, text, self.icon.icon())
