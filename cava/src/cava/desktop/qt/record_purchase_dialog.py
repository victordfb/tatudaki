from collections.abc import Callable

from PySide6.QtWidgets import QDialog, QFormLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from cava.desktop.messages import (
    AMOUNT_PAID,
    CANCEL,
    CONFIRM,
    DISMISS_TITLE,
    REASON,
    RECORD_TITLE,
    SHIPPING_PAID,
    TRACKING,
)

type RecordSubmit = Callable[[str, str, str], str | None]
type DismissSubmit = Callable[[str], str | None]


class _SubmitDialog(QDialog):
    def __init__(self, title: str, parent: QWidget | None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.form = QFormLayout()
        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet("color: #b00020")
        self.error_label.hide()
        self.confirm_button = QPushButton(CONFIRM)
        self.cancel_button = QPushButton(CANCEL)
        self.confirm_button.setDefault(True)
        layout = QVBoxLayout(self)
        layout.addLayout(self.form)
        layout.addWidget(self.error_label)
        layout.addWidget(self.confirm_button)
        layout.addWidget(self.cancel_button)
        self.confirm_button.clicked.connect(self._confirm)
        self.cancel_button.clicked.connect(self.reject)

    def _confirm(self) -> None:
        problem = self._submit()
        if problem is None:
            self.accept()
        else:
            self.error_label.setText(problem)
            self.error_label.show()

    def _submit(self) -> str | None:
        raise NotImplementedError


class RecordPurchaseDialog(_SubmitDialog):
    """Asks what was paid; stays open, showing the reason, while the view model refuses the input."""

    def __init__(self, heading: str, submit: RecordSubmit, parent: QWidget | None = None) -> None:
        super().__init__(RECORD_TITLE, parent)
        self._submit_record = submit
        self.heading_label = QLabel(heading)
        self.amount_edit = QLineEdit()
        self.shipping_edit = QLineEdit()
        self.tracking_edit = QLineEdit()
        self.form.addRow(self.heading_label)
        self.form.addRow(AMOUNT_PAID, self.amount_edit)
        self.form.addRow(SHIPPING_PAID, self.shipping_edit)
        self.form.addRow(TRACKING, self.tracking_edit)

    def _submit(self) -> str | None:
        return self._submit_record(self.amount_edit.text(), self.shipping_edit.text(), self.tracking_edit.text())


class DismissDialog(_SubmitDialog):
    def __init__(self, submit: DismissSubmit, parent: QWidget | None = None) -> None:
        super().__init__(DISMISS_TITLE, parent)
        self._submit_dismiss = submit
        self.reason_edit = QLineEdit()
        self.form.addRow(REASON, self.reason_edit)

    def _submit(self) -> str | None:
        return self._submit_dismiss(self.reason_edit.text())
