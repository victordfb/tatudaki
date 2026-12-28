from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QTabWidget, QVBoxLayout, QWidget

from cava.desktop.cashback_view_model import CashbackViewModel
from cava.desktop.coupons_view_model import CouponsViewModel
from cava.desktop.messages import (
    LOADING,
    NO_SOURCES,
    OPEN_BROWSER,
    REFRESH,
    RUN_NOW,
    TAB_CASHBACK,
    TAB_COUPONS,
    TAB_SOURCES,
)
from cava.desktop.qt.cashback_widget import CashbackTab
from cava.desktop.qt.coupons_widget import CouponsTab
from cava.desktop.qt.layout_support import clear_layout
from cava.desktop.sources_model import SourceRowModel
from cava.desktop.sources_view_model import SourcesViewModel


class SourcesTab(QWidget):
    """Each source: its health, "Executar agora" and "Abrir navegador"; thin over `SourcesViewModel`."""

    def __init__(self, view_model: SourcesViewModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._vm = view_model
        self.status_label = QLabel()
        self.refresh_button = QPushButton(REFRESH)
        self.run_buttons: dict[str, QPushButton] = {}
        self.open_buttons: dict[str, QPushButton] = {}
        self.row_labels: dict[str, QLabel] = {}
        self.message_labels: dict[str, QLabel] = {}
        self._rows_layout = QVBoxLayout()
        top = QHBoxLayout()
        top.addWidget(self.status_label, 1)
        top.addWidget(self.refresh_button)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addLayout(self._rows_layout)
        layout.addStretch(1)
        self.refresh_button.clicked.connect(lambda _checked=False: self._vm.refresh())
        view_model.add_listener(self.refresh)
        self.refresh()

    def reload(self) -> None:
        self._vm.refresh()

    def refresh(self) -> None:
        self.refresh_button.setEnabled(self._vm.state != "loading")
        if self._vm.state == "error" and self._vm.message:
            self.status_label.setText(self._vm.message)
        elif self._vm.state == "loading" and not self._vm.rows:
            self.status_label.setText(LOADING)
        elif self._vm.state == "ready" and not self._vm.rows:
            self.status_label.setText(NO_SOURCES)
        else:
            self.status_label.setText("")
        clear_layout(self._rows_layout)
        self.run_buttons.clear()
        self.open_buttons.clear()
        self.row_labels.clear()
        self.message_labels.clear()
        for row in self._vm.rows:
            self._rows_layout.addWidget(self._build(row))

    def _build(self, row: SourceRowModel) -> QWidget:
        frame = QFrame()
        frame.setFrameShape(QFrame.Shape.StyledPanel)
        details = QLabel("\n".join([f"{row.name}: {row.health_text}", *self._detail_lines(row)]))
        details.setWordWrap(True)
        message = QLabel(self._vm.row_message(row.source_id) or "")
        message.setWordWrap(True)
        run = QPushButton(RUN_NOW)
        run.setEnabled(self._vm.can_run(row.source_id))
        run.clicked.connect(lambda _checked=False, source=row.source_id: self._vm.run_now(source))
        browser = QPushButton(OPEN_BROWSER)
        browser.setEnabled(self._vm.can_open(row.source_id))
        browser.clicked.connect(lambda _checked=False, source=row.source_id: self._vm.open_browser(source))
        buttons = QHBoxLayout()
        buttons.addWidget(run)
        buttons.addWidget(browser)
        buttons.addStretch(1)
        box = QVBoxLayout(frame)
        box.addWidget(details)
        box.addWidget(message)
        box.addLayout(buttons)
        self.run_buttons[row.source_id] = run
        self.open_buttons[row.source_id] = browser
        self.row_labels[row.source_id] = details
        self.message_labels[row.source_id] = message
        return frame

    @staticmethod
    def _detail_lines(row: SourceRowModel) -> list[str]:
        parts = (
            row.reason_text,
            row.since_text,
            row.last_run_text,
            row.last_healthy_text,
            row.last_error_text,
            row.stale_text,
        )
        return [part for part in parts if part]


class SourcesWidget(QWidget):
    """Screen 6: three tabs, Fontes, Cupons and Cashback; each loads when the screen is shown."""

    def __init__(
        self,
        sources: SourcesViewModel,
        coupons: CouponsViewModel,
        cashback: CashbackViewModel,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.sources_tab = SourcesTab(sources)
        self.coupons_tab = CouponsTab(coupons)
        self.cashback_tab = CashbackTab(cashback)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.sources_tab, TAB_SOURCES)
        self.tabs.addTab(self.coupons_tab, TAB_COUPONS)
        self.tabs.addTab(self.cashback_tab, TAB_CASHBACK)
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self.reload()

    def reload(self) -> None:
        self.sources_tab.reload()
        self.coupons_tab.reload()
        self.cashback_tab.reload()
