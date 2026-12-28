from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from cava.desktop.cashback_model import CashbackForm
from cava.desktop.cashback_view_model import CashbackViewModel
from cava.desktop.messages import (
    ADD_RULE,
    CASHBACK_CAP,
    CASHBACK_KIND,
    CASHBACK_MINIMUM,
    CASHBACK_PERCENT,
    CASHBACK_PROVIDER,
    CASHBACK_SOURCE,
    CASHBACK_VALID_UNTIL,
    CASHBACK_VOID,
    KIND_PORTAL,
    KIND_SOURCE_PROGRAM,
    NO_RULES,
    PROVIDER_SCOPE_NOTE,
    PROVIDER_SWITCH_OFF,
    PROVIDER_SWITCH_ON,
    REFRESH,
)

_COLUMNS = ("Fonte / provedor", "Tipo", "Condições", "Situação", "Origem", "Versão")


class CashbackTab(QWidget):
    """The current cashback rules, a form to type one in, and the switch of a provider."""

    def __init__(self, view_model: CashbackViewModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._vm = view_model
        self.table = QTableWidget(0, len(_COLUMNS))
        self.table.setHorizontalHeaderLabels(list(_COLUMNS))
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet("color: #b00020")
        self.refresh_button = QPushButton(REFRESH)
        self.on_button = QPushButton(PROVIDER_SWITCH_ON)
        self.off_button = QPushButton(PROVIDER_SWITCH_OFF)
        self.source_combo = QComboBox()
        self.provider_edit = QLineEdit()
        self.kind_combo = QComboBox()
        self.kind_combo.addItem(KIND_PORTAL, "portal")
        self.kind_combo.addItem(KIND_SOURCE_PROGRAM, "source_program")
        self.percent_edit = QLineEdit()
        self.cap_edit = QLineEdit()
        self.minimum_edit = QLineEdit()
        self.valid_until_edit = QLineEdit()
        self.valid_until_edit.setPlaceholderText("dd/mm/aaaa")
        self.void_check = QCheckBox(CASHBACK_VOID)
        self.add_button = QPushButton(ADD_RULE)

        form = QVBoxLayout()
        for label, widget in (
            (CASHBACK_SOURCE, self.source_combo),
            (CASHBACK_PROVIDER, self.provider_edit),
            (CASHBACK_KIND, self.kind_combo),
            (CASHBACK_PERCENT, self.percent_edit),
            (CASHBACK_CAP, self.cap_edit),
            (CASHBACK_MINIMUM, self.minimum_edit),
            (CASHBACK_VALID_UNTIL, self.valid_until_edit),
        ):
            line = QHBoxLayout()
            line.addWidget(QLabel(label))
            line.addWidget(widget, 1)
            form.addLayout(line)
        form.addWidget(self.void_check)
        form.addWidget(self.add_button)
        switches = QHBoxLayout()
        switches.addWidget(self.on_button)
        switches.addWidget(self.off_button)
        switches.addWidget(QLabel(PROVIDER_SCOPE_NOTE), 1)
        top = QHBoxLayout()
        top.addWidget(self.status_label, 1)
        top.addWidget(self.refresh_button)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.error_label)
        layout.addWidget(self.table, 1)
        layout.addLayout(switches)
        layout.addLayout(form)

        self.refresh_button.clicked.connect(lambda _checked=False: self._vm.refresh())
        self.add_button.clicked.connect(lambda _checked=False: self._vm.add(self.read_form()))
        self.on_button.clicked.connect(lambda _checked=False: self._switch(True))
        self.off_button.clicked.connect(lambda _checked=False: self._switch(False))
        view_model.add_listener(self.refresh)
        self.refresh()

    def reload(self) -> None:
        self._vm.refresh()

    def refresh(self) -> None:
        rows = self._vm.rows
        self.table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            terms = row.terms if row.void_text is None else f"{row.terms}; {row.void_text}"
            for column, value in enumerate((row.label, row.kind, terms, row.status, row.origin, row.version_text)):
                self.table.setItem(index, column, QTableWidgetItem(value))
        known = [self.source_combo.itemText(i) for i in range(self.source_combo.count())]
        if known != list(self._vm.sources):
            self.source_combo.clear()
            self.source_combo.addItems(list(self._vm.sources))
        busy = self._vm.state == "loading"
        for button in (self.add_button, self.on_button, self.off_button):
            button.setEnabled(not busy)
        self.status_label.setText(self._vm.message or (NO_RULES if not rows and self._vm.state == "ready" else ""))
        self.error_label.setText(self._vm.error or "")
        self.error_label.setVisible(bool(self._vm.error))

    def _switch(self, enabled: bool) -> None:
        index = self.table.currentRow()
        rows = self._vm.rows
        if 0 <= index < len(rows):
            self._vm.set_enabled(rows[index].provider, enabled)

    def read_form(self) -> CashbackForm:
        return CashbackForm(
            source=self.source_combo.currentText(),
            provider=self.provider_edit.text(),
            kind=self.kind_combo.currentData(),
            percent=self.percent_edit.text(),
            cap=self.cap_edit.text(),
            minimum=self.minimum_edit.text(),
            valid_until=self.valid_until_edit.text(),
            void_with_outside_coupons=self.void_check.isChecked(),
        )
