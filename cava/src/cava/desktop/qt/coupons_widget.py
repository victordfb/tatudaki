from uuid import UUID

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

from cava.desktop.coupons_model import CouponForm
from cava.desktop.coupons_view_model import CouponsViewModel
from cava.desktop.messages import (
    ADD_COUPON,
    BASE_ELIGIBLE_ITEMS,
    BASE_WHOLE_ORDER,
    COUPON_CAP,
    COUPON_CASHBACK_PROVIDER,
    COUPON_CODE,
    COUPON_EXPIRES,
    COUPON_FAILED_BUTTON,
    COUPON_FAILED_NOTE,
    COUPON_KIND,
    COUPON_MINIMUM,
    COUPON_MINIMUM_BASE,
    COUPON_MULTI_USE,
    COUPON_SELLER,
    COUPON_SOURCE,
    COUPON_STACKABLE,
    COUPON_VALUE,
    COUPON_WHOLE_ORDER_NOTE,
    COUPON_WORKED,
    KIND_AMOUNT,
    KIND_FREE_SHIPPING,
    KIND_PERCENT,
    NO_COUPONS,
    REFRESH,
    STACKABLE_NO,
    STACKABLE_UNKNOWN,
    STACKABLE_YES,
)

_COLUMNS = ("Fonte", "Vendedor", "Código", "Desconto", "Validade", "Verificação", "Origem")
_KINDS = (("percent", KIND_PERCENT), ("amount", KIND_AMOUNT), ("free_shipping", KIND_FREE_SHIPPING))
_BASES = (("", ""), ("eligible_items", BASE_ELIGIBLE_ITEMS), ("whole_order", BASE_WHOLE_ORDER))
_STACKABLE = (("unknown", STACKABLE_UNKNOWN), ("yes", STACKABLE_YES), ("no", STACKABLE_NO))


def _combo(options: tuple[tuple[str, str], ...]) -> QComboBox:
    combo = QComboBox()
    for key, label in options:
        combo.addItem(label, key)
    return combo


class CouponsTab(QWidget):
    """The stored coupons, a form for a coupon found by hand, and what happened at checkout."""

    def __init__(self, view_model: CouponsViewModel, parent: QWidget | None = None) -> None:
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
        self.worked_button = QPushButton(COUPON_WORKED)
        self.failed_button = QPushButton(COUPON_FAILED_BUTTON)
        self.note_edit = QLineEdit()
        self.note_edit.setPlaceholderText(COUPON_FAILED_NOTE)
        self.source_combo = QComboBox()
        self.seller_edit = QLineEdit()
        self.code_edit = QLineEdit()
        self.kind_combo = _combo(_KINDS)
        self.value_edit = QLineEdit()
        self.cap_edit = QLineEdit()
        self.minimum_edit = QLineEdit()
        self.base_combo = _combo(_BASES)
        self.stackable_combo = _combo(_STACKABLE)
        self.multi_use_check = QCheckBox(COUPON_MULTI_USE)
        self.expires_edit = QLineEdit()
        self.expires_edit.setPlaceholderText("dd/mm/aaaa")
        self.provider_edit = QLineEdit()
        self.add_button = QPushButton(ADD_COUPON)

        form = QVBoxLayout()
        for label, widget in (
            (COUPON_SOURCE, self.source_combo),
            (COUPON_SELLER, self.seller_edit),
            (COUPON_CODE, self.code_edit),
            (COUPON_KIND, self.kind_combo),
            (COUPON_VALUE, self.value_edit),
            (COUPON_CAP, self.cap_edit),
            (COUPON_MINIMUM, self.minimum_edit),
            (COUPON_MINIMUM_BASE, self.base_combo),
            (COUPON_STACKABLE, self.stackable_combo),
            (COUPON_EXPIRES, self.expires_edit),
            (COUPON_CASHBACK_PROVIDER, self.provider_edit),
        ):
            line = QHBoxLayout()
            line.addWidget(QLabel(label))
            line.addWidget(widget, 1)
            form.addLayout(line)
        form.addWidget(self.multi_use_check)
        form.addWidget(QLabel(COUPON_WHOLE_ORDER_NOTE))
        form.addWidget(self.add_button)
        actions = QHBoxLayout()
        actions.addWidget(self.worked_button)
        actions.addWidget(self.note_edit, 1)
        actions.addWidget(self.failed_button)
        top = QHBoxLayout()
        top.addWidget(self.status_label, 1)
        top.addWidget(self.refresh_button)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.error_label)
        layout.addWidget(self.table, 1)
        layout.addLayout(actions)
        layout.addLayout(form)

        self.refresh_button.clicked.connect(lambda _checked=False: self._vm.refresh())
        self.add_button.clicked.connect(lambda _checked=False: self._add())
        self.worked_button.clicked.connect(lambda _checked=False: self._worked())
        self.failed_button.clicked.connect(lambda _checked=False: self._failed())
        view_model.add_listener(self.refresh)
        self.refresh()

    def reload(self) -> None:
        self._vm.refresh()

    def refresh(self) -> None:
        rows = self._vm.rows
        self.table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            values = (row.source, row.seller, row.code, row.discount, row.expiry, row.verification, row.origin)
            for column, value in enumerate(values):
                self.table.setItem(index, column, QTableWidgetItem(value))
        known = [self.source_combo.itemText(i) for i in range(self.source_combo.count())]
        if known != list(self._vm.sources):
            self.source_combo.clear()
            self.source_combo.addItems(list(self._vm.sources))
        busy = self._vm.state == "loading"
        for button in (self.add_button, self.worked_button, self.failed_button):
            button.setEnabled(not busy)
        self.status_label.setText(self._vm.message or (NO_COUPONS if not rows and self._vm.state == "ready" else ""))
        self.error_label.setText(self._vm.error or "")
        self.error_label.setVisible(bool(self._vm.error))

    def _selected_id(self) -> UUID | None:
        index = self.table.currentRow()
        rows = self._vm.rows
        return rows[index].coupon_id if 0 <= index < len(rows) else None

    def _worked(self) -> None:
        coupon_id = self._selected_id()
        if coupon_id is not None:
            self._vm.verify(coupon_id)

    def _failed(self) -> None:
        coupon_id = self._selected_id()
        if coupon_id is not None:
            self._vm.mark_failed(coupon_id, self.note_edit.text())

    def _add(self) -> None:
        self._vm.add(self.read_form())

    def read_form(self) -> CouponForm:
        return CouponForm(
            source=self.source_combo.currentText(),
            seller=self.seller_edit.text(),
            code=self.code_edit.text(),
            discount_kind=self.kind_combo.currentData(),
            value=self.value_edit.text(),
            cap=self.cap_edit.text(),
            minimum=self.minimum_edit.text(),
            minimum_base=self.base_combo.currentData(),
            stackable=self.stackable_combo.currentData(),
            multi_use=self.multi_use_check.isChecked(),
            expires_on=self.expires_edit.text(),
            cashback_provider=self.provider_edit.text(),
        )
