import logging
from collections.abc import Callable
from urllib.parse import urlsplit

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QShowEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from cava.desktop.messages import (
    ACCESSORY_HINT,
    CANDIDATES,
    CONFIRM_TITLE,
    LISTING_TITLE,
    LOADING,
    NO_CANDIDATES,
    NO_REVIEW_ITEMS,
    OPEN_LISTING,
    OPENED_AT,
    REFRESH,
)
from cava.desktop.review_queue_model import AnswerOption
from cava.desktop.review_queue_view_model import ReviewQueueViewModel

_logger = logging.getLogger("cava.desktop")


def _ask(parent: QWidget, text: str) -> bool:
    answer = QMessageBox.question(parent, CONFIRM_TITLE, text)
    return answer == QMessageBox.StandardButton.Yes


def _open_in_system_browser(url: str) -> None:
    QDesktopServices.openUrl(QUrl(url))


class ReviewWidget(QWidget):
    """Screen 5: thin over `ReviewQueueViewModel`; loads when shown, asks before every answer."""

    def __init__(
        self,
        view_model: ReviewQueueViewModel,
        confirm: Callable[[QWidget, str], bool] = _ask,
        open_url: Callable[[str], None] = _open_in_system_browser,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._vm = view_model
        self._confirm = confirm
        self._open_url = open_url
        self.hint_label = QLabel(ACCESSORY_HINT)
        self.hint_label.setWordWrap(True)
        self.hint_label.setStyleSheet("background: #fff3cd; padding: 6px")
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.refresh_button = QPushButton(REFRESH)
        self.list_widget = QListWidget()
        self.detail_label = QLabel()
        self.detail_label.setWordWrap(True)
        self.open_listing_button = QPushButton(OPEN_LISTING)
        self.candidates_label = QLabel()
        self.candidates_label.setWordWrap(True)
        self.answer_buttons: list[QPushButton] = []
        self._answers_layout = QVBoxLayout()

        top = QHBoxLayout()
        top.addWidget(self.status_label, 1)
        top.addWidget(self.refresh_button)
        detail = QVBoxLayout()
        detail.addWidget(self.detail_label)
        detail.addWidget(self.open_listing_button)
        detail.addWidget(self.candidates_label)
        detail.addLayout(self._answers_layout)
        detail.addStretch(1)
        body = QHBoxLayout()
        body.addWidget(self.list_widget, 1)
        body.addLayout(detail, 2)
        layout = QVBoxLayout(self)
        layout.addWidget(self.hint_label)
        layout.addLayout(top)
        layout.addLayout(body, 1)

        self.refresh_button.clicked.connect(lambda _checked=False: self._vm.refresh())
        self.open_listing_button.clicked.connect(lambda _checked=False: self._open_listing())
        self.list_widget.currentRowChanged.connect(self._row_changed)
        view_model.add_listener(self.refresh)
        self.refresh()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self.reload()

    def reload(self) -> None:
        self._vm.refresh()

    def refresh(self) -> None:
        rows = self._vm.rows
        summaries = [row.summary for row in rows]
        shown = [self.list_widget.item(i).text() for i in range(self.list_widget.count())]
        current = next((i for i, row in enumerate(rows) if row.item_id == self._vm.selected), -1)
        self.list_widget.blockSignals(True)
        if summaries != shown:
            self.list_widget.clear()
            self.list_widget.addItems(summaries)
        self.list_widget.setCurrentRow(current)
        self.list_widget.blockSignals(False)
        busy = self._vm.state in ("loading", "answering")
        self.refresh_button.setEnabled(self._vm.state != "loading")
        if self._vm.message:
            self.status_label.setText(self._vm.message)
        elif self._vm.state == "loading" and not rows:
            self.status_label.setText(LOADING)
        elif self._vm.state in ("ready", "error") and not rows:
            self.status_label.setText(NO_REVIEW_ITEMS)
        else:
            self.status_label.setText("")
        self._show_detail(enabled=not busy)

    def _show_detail(self, enabled: bool) -> None:
        for button in self.answer_buttons:
            self._answers_layout.removeWidget(button)
            button.deleteLater()
        self.answer_buttons = []
        row = self._vm.selected_row
        self.detail_label.setVisible(row is not None)
        self.open_listing_button.setVisible(row is not None)
        self.candidates_label.setVisible(row is not None)
        if row is None:
            return
        opened = OPENED_AT.format(when=row.opened_text)
        self.detail_label.setText(f"{LISTING_TITLE}: {row.title}\n{row.source_name} — {opened}\n{row.codes_text}")
        lines = [f"• {candidate.text}" for candidate in row.candidates]
        self.candidates_label.setText(f"{CANDIDATES}:\n" + ("\n".join(lines) if lines else NO_CANDIDATES))
        for option in row.options:
            button = QPushButton(option.label)
            button.setEnabled(enabled)
            button.clicked.connect(lambda _checked=False, chosen=option: self.answer(chosen))
            self._answers_layout.addWidget(button)
            self.answer_buttons.append(button)

    def answer(self, option: AnswerOption) -> None:
        if self._confirm(self, option.confirmation):
            self._vm.answer(option)

    def _row_changed(self, index: int) -> None:
        rows = self._vm.rows
        self._vm.select(rows[index].item_id if 0 <= index < len(rows) else None)

    def _open_listing(self) -> None:
        row = self._vm.selected_row
        if row is None:
            return
        if urlsplit(row.url).scheme not in ("http", "https"):
            _logger.warning("A listing address that is not http or https was not opened")
            return
        self._open_url(row.url)
