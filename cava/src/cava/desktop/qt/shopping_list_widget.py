from collections.abc import Callable
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from cava.desktop.messages import (
    DEADLINE,
    FILE_DIALOG_TITLE,
    FILE_LOADED,
    INCLUDE_STALE,
    LIST_HINT,
    LIST_NAME,
    OPEN_FILE,
    OPEN_SETTINGS,
    PLAN_BUTTON,
    PLANNING,
)
from cava.desktop.shopping_list_view_model import ShoppingListViewModel


def _ask_for_file(parent: QWidget) -> Path | None:
    chosen, _ = QFileDialog.getOpenFileName(parent, FILE_DIALOG_TITLE)
    return Path(chosen) if chosen else None


class ShoppingListWidget(QWidget):
    """Screen 1: thin over `ShoppingListViewModel`; it copies the inputs into it and shows its state."""

    def __init__(
        self,
        view_model: ShoppingListViewModel,
        choose_file: Callable[[QWidget], Path | None] = _ask_for_file,
        parent: QWidget | None = None,
        on_open_settings: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._vm = view_model
        self._choose_file = choose_file
        self._file_name: str | None = None
        self._can_open_settings = on_open_settings is not None
        self.text_edit = QPlainTextEdit()
        self.text_edit.setPlaceholderText(LIST_HINT)
        self.file_button = QPushButton(OPEN_FILE)
        self.file_label = QLabel()
        self.file_label.hide()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(view_model.default_name())
        self.deadline_edit = QLineEdit()
        self.deadline_edit.setPlaceholderText("dd/mm/aaaa")
        self.stale_check = QCheckBox(INCLUDE_STALE)
        self.plan_button = QPushButton(PLAN_BUTTON)
        self.status_label = QLabel()
        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet("color: #b00020")
        self.error_label.hide()
        self.notice_label = QLabel()
        self.notice_label.setWordWrap(True)
        self.notice_label.setStyleSheet("background: #fff3cd; padding: 6px")
        self.notice_label.hide()
        self.settings_button = QPushButton(OPEN_SETTINGS)
        self.settings_button.hide()

        form = QHBoxLayout()
        form.addWidget(QLabel(LIST_NAME))
        form.addWidget(self.name_edit)
        form.addWidget(QLabel(DEADLINE))
        form.addWidget(self.deadline_edit)
        layout = QVBoxLayout(self)
        layout.addWidget(self.text_edit, 1)
        layout.addWidget(self.file_button)
        layout.addWidget(self.file_label)
        layout.addLayout(form)
        layout.addWidget(self.stale_check)
        layout.addWidget(self.plan_button)
        layout.addWidget(self.status_label)
        layout.addWidget(self.error_label)
        layout.addWidget(self.notice_label)
        layout.addWidget(self.settings_button)

        self.text_edit.textChanged.connect(self._typed)
        self.file_button.clicked.connect(self._pick_file)
        self.plan_button.clicked.connect(self._plan)
        if on_open_settings is not None:
            self.settings_button.clicked.connect(lambda _checked=False: on_open_settings())
        view_model.add_listener(self.refresh)
        self.refresh()

    def load_path(self, path: Path) -> None:
        if not self._vm.load_file(path):
            return
        self._file_name = path.name
        self.text_edit.blockSignals(True)
        self.text_edit.clear()
        self.text_edit.blockSignals(False)
        self.file_label.setText(FILE_LOADED.format(name=path.name))
        self.file_label.show()

    def refresh(self) -> None:
        planning = self._vm.state == "planning"
        self.plan_button.setEnabled(not planning)
        self.status_label.setText(PLANNING if planning else "")
        message = self._vm.message
        self.error_label.setText(message or "")
        self.error_label.setVisible(self._vm.state == "error" and bool(message))
        notice = self._vm.notice
        self.notice_label.setText(notice or "")
        self.notice_label.setVisible(notice is not None)
        self.settings_button.setVisible(notice is not None and self._can_open_settings)

    def _typed(self) -> None:
        if self.text_edit.toPlainText():
            self._file_name = None
            self.file_label.hide()

    def _pick_file(self) -> None:
        path = self._choose_file(self)
        if path is not None:
            self.load_path(path)

    def _plan(self) -> None:
        if self._file_name is None:
            self._vm.text = self.text_edit.toPlainText()
        self._vm.name = self.name_edit.text()
        self._vm.deadline_text = self.deadline_edit.text()
        self._vm.include_stale = self.stale_check.isChecked()
        self._vm.plan()
