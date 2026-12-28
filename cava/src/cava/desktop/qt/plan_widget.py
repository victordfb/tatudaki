from collections.abc import Callable
from uuid import UUID

from PySide6.QtWidgets import (
    QComboBox,
    QGroupBox,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from cava.desktop.messages import (
    CASHBACK,
    DISCOUNT,
    DISMISS_LIST,
    HISTORY,
    MARK_BOUGHT,
    NO_PLAN_OPEN,
    ORDER_TITLE,
    ORDER_TOTAL,
    PAY_NOW,
    REAL_TOTAL,
    REPLAN_REMAINING,
)
from cava.desktop.plan_screen_model import OrderModel, PlanScreenModel, TotalsModel
from cava.desktop.plan_view_model import PlanViewModel
from cava.desktop.qt.record_purchase_dialog import DismissDialog, DismissSubmit, RecordPurchaseDialog, RecordSubmit

type RecordDialogFactory = Callable[[str, RecordSubmit, QWidget], RecordPurchaseDialog]
type DismissDialogFactory = Callable[[DismissSubmit, QWidget], DismissDialog]


def _record_dialog(heading: str, submit: RecordSubmit, parent: QWidget) -> RecordPurchaseDialog:
    return RecordPurchaseDialog(heading, submit, parent)


def _dismiss_dialog(submit: DismissSubmit, parent: QWidget) -> DismissDialog:
    return DismissDialog(submit, parent)


def _label(text: str, parent: QWidget | None = None, error: bool = False) -> QLabel:
    label = QLabel(text, parent)
    label.setWordWrap(True)
    if error:
        label.setStyleSheet("color: #b00020")
    return label


class PlanWidget(QWidget):
    """Screen 2: renders the `PlanScreenModel` of a `PlanViewModel` and sends the user's intents back to it."""

    def __init__(
        self,
        view_model: PlanViewModel,
        record_dialog: RecordDialogFactory = _record_dialog,
        dismiss_dialog: DismissDialogFactory = _dismiss_dialog,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._vm = view_model
        self._record_dialog = record_dialog
        self._dismiss_dialog = dismiss_dialog
        self.dialog: RecordPurchaseDialog | DismissDialog | None = None
        self.mark_buttons: dict[int, QPushButton] = {}
        self.history_combo: QComboBox | None = None
        self.replan_button: QPushButton | None = None
        self.dismiss_button: QPushButton | None = None
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        layout = QVBoxLayout(self)
        layout.addWidget(self._scroll)
        view_model.add_listener(self.refresh)
        self.refresh()

    def texts(self) -> list[str]:
        """Every label text now on the screen, in order: what a person reads."""
        content = self._scroll.widget()
        if content is None:
            return []
        return [label.text() for label in content.findChildren(QLabel)]

    def refresh(self) -> None:
        self.mark_buttons = {}
        self.history_combo = None
        self.replan_button = None
        self.dismiss_button = None
        content = QWidget()
        layout = QVBoxLayout(content)
        self._build(layout, content)
        layout.addStretch(1)
        self._scroll.setWidget(content)

    def _build(self, layout: QVBoxLayout, parent: QWidget) -> None:
        vm = self._vm
        if vm.message:
            layout.addWidget(_label(vm.message, parent, error=True))
        for notice in vm.notices:
            layout.addWidget(_label(notice, parent))
        model = vm.model
        if model is None:
            layout.addWidget(_label(NO_PLAN_OPEN, parent))
            return
        self._build_header(layout, parent, model)
        self._build_totals(layout, parent, model)
        for order in model.orders:
            layout.addWidget(self._order_box(order, parent))
        if model.orders_empty_text:
            layout.addWidget(_label(model.orders_empty_text, parent))
        self._build_footer(layout, parent, model)

    def _build_header(self, layout: QVBoxLayout, parent: QWidget, model: PlanScreenModel) -> None:
        layout.addWidget(_label(model.title, parent))
        layout.addWidget(_label(model.created, parent))
        layout.addWidget(_label(model.data_as_of, parent))
        for flag in model.flags:
            layout.addWidget(_label(flag, parent, error=True))
        if model.incomplete_banner:
            layout.addWidget(_label(model.incomplete_banner, parent, error=True))
        if model.read_only_note:
            layout.addWidget(_label(model.read_only_note, parent))
        if model.history:
            layout.addWidget(_label(HISTORY, parent))
            combo = QComboBox(parent)
            for row in model.history:
                combo.addItem(row.text, row.plan_id)
            current = next((i for i, row in enumerate(model.history) if row.plan_id == model.plan_id), -1)
            combo.setCurrentIndex(current)
            combo.activated.connect(self._history_chosen)
            self.history_combo = combo
            layout.addWidget(combo)

    def _build_totals(self, layout: QVBoxLayout, parent: QWidget, model: PlanScreenModel) -> None:
        layout.addWidget(self._totals_box(model.totals, parent))
        layout.addWidget(self._totals_box(model.optimistic_totals, parent))

    def _totals_box(self, totals: TotalsModel, parent: QWidget) -> QGroupBox:
        box = QGroupBox(totals.title, parent)
        inner = QVBoxLayout(box)
        inner.addWidget(_label(f"{PAY_NOW}: {totals.pay_now}", box))
        inner.addWidget(_label(f"{CASHBACK}: {totals.cashback}", box))
        inner.addWidget(_label(f"{REAL_TOTAL}: {totals.real_total}", box))
        return box

    def _order_box(self, order: OrderModel, parent: QWidget) -> QGroupBox:
        box = QGroupBox(ORDER_TITLE.format(number=order.order_number, title=order.title), parent)
        inner = QVBoxLayout(box)
        texts = [order.payment, *order.lines, *order.extras, order.shipping, *order.coupons]
        if order.discount:
            texts.append(f"{DISCOUNT}: {order.discount}")
        texts += [f"{ORDER_TOTAL}: {order.total}", f"{CASHBACK}: {order.cashback}", f"{REAL_TOTAL}: {order.real_total}"]
        if order.arrival:
            texts.append(order.arrival)
        if order.optimistic_total:
            texts.append(order.optimistic_total)
        texts += order.warnings
        purchase = order.purchase
        if purchase is not None:
            texts += [purchase.paid, purchase.deviation]
            texts += [text for text in (purchase.shipping_deviation, purchase.tracking, purchase.flag) if text]
        for text in texts:
            inner.addWidget(_label(text, box))
        if order.can_mark_bought:
            button = QPushButton(MARK_BOUGHT, box)
            button.setEnabled(not self._vm.busy)
            button.clicked.connect(lambda _checked=False, number=order.order_number: self._mark_bought(number))
            self.mark_buttons[order.order_number] = button
            inner.addWidget(button)
        return box

    def _build_footer(self, layout: QVBoxLayout, parent: QWidget, model: PlanScreenModel) -> None:
        layout.addWidget(_label(model.deadline.summary, parent))
        for line in model.deadline.late_lines:
            layout.addWidget(_label(line, parent, error=True))
        for missing in model.unfulfillable:
            layout.addWidget(_label(missing.text, parent, error=True))
        if model.review_notice:
            layout.addWidget(_label(model.review_notice, parent))
        layout.addWidget(_label(model.savings.single_store, parent))
        layout.addWidget(_label(model.savings.cheapest_per_item, parent))
        if model.accuracy:
            layout.addWidget(_label(model.accuracy, parent))
        if not model.read_only:
            self.replan_button = QPushButton(REPLAN_REMAINING, parent)
            self.dismiss_button = QPushButton(DISMISS_LIST, parent)
            self.replan_button.setEnabled(model.can_replan and not self._vm.busy)
            self.dismiss_button.setEnabled(model.can_dismiss and not self._vm.busy)
            self.replan_button.clicked.connect(self._vm.replan_remaining)
            self.dismiss_button.clicked.connect(self._dismiss)
            layout.addWidget(self.replan_button)
            layout.addWidget(self.dismiss_button)

    def _history_chosen(self, index: int) -> None:
        plan_id = self.history_combo.itemData(index) if self.history_combo is not None else None
        if isinstance(plan_id, UUID):
            self._vm.open(plan_id)

    def _mark_bought(self, order_number: int) -> None:
        model = self._vm.model
        order = next((o for o in model.orders if o.order_number == order_number), None) if model else None
        if order is None:
            return
        heading = ORDER_TITLE.format(number=order.order_number, title=order.title)

        def submit(amount: str, shipping: str, tracking: str) -> str | None:
            return self._vm.mark_bought(order_number, amount, shipping, tracking)

        self.dialog = self._record_dialog(heading, submit, self)
        self.dialog.open()

    def _dismiss(self) -> None:
        self.dialog = self._dismiss_dialog(self._vm.dismiss, self)
        self.dialog.open()
