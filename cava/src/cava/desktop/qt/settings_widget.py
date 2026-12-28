from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from cava.desktop.messages import (
    BROWSER_DOWNLOAD,
    BROWSER_RETRY,
    CEP_EMPTY_PROMPT,
    SETTINGS_ADD_TIME,
    SETTINGS_AUTOSTART,
    SETTINGS_AUTOSTART_UNAVAILABLE,
    SETTINGS_BROWSER,
    SETTINGS_CEP_PLACEHOLDER,
    SETTINGS_DATA_FOLDER,
    SETTINGS_NEW_TIME_PLACEHOLDER,
    SETTINGS_OPEN_FOLDER,
    SETTINGS_OPEN_SHIPPING_FILE,
    SETTINGS_READ_ONLY,
    SETTINGS_REMOVE_TIME,
    SETTINGS_RUN_TIMES,
    SETTINGS_SAVE,
    SETTINGS_SHIPPING_FILE,
    SETTINGS_SHIPPING_SUMMARY,
    SETTINGS_WINDOWS_NOTIFICATIONS,
    SETTINGS_WORKSHOP_CEP,
)
from cava.desktop.settings_port import SettingsForm
from cava.desktop.settings_view_model import SettingsViewModel

PROGRESS_REFRESH_MS = 500


def open_with_desktop(path: Path) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


class SettingsWidget(QWidget):
    """The Settings screen: thin over `SettingsViewModel`; it copies the typed values into it on "Salvar"."""

    def __init__(
        self,
        view_model: SettingsViewModel,
        open_path: Callable[[Path], None] = open_with_desktop,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._vm = view_model
        self._open_path = open_path
        self._populated: object | None = None
        self.cep_prompt = _label(CEP_EMPTY_PROMPT, "background: #fff3cd; padding: 6px")
        self.cep_edit = QLineEdit()
        self.cep_edit.setPlaceholderText(SETTINGS_CEP_PLACEHOLDER)
        self.cep_error = _label("", "color: #b00020")
        self.times_list = QListWidget()
        self.times_list.setMaximumHeight(110)
        self.time_edit = QLineEdit()
        self.time_edit.setPlaceholderText(SETTINGS_NEW_TIME_PLACEHOLDER)
        self.add_time_button = QPushButton(SETTINGS_ADD_TIME)
        self.remove_time_button = QPushButton(SETTINGS_REMOVE_TIME)
        self.times_error = _label("", "color: #b00020")
        self.notifications_check = QCheckBox(SETTINGS_WINDOWS_NOTIFICATIONS)
        self.autostart_check = QCheckBox(SETTINGS_AUTOSTART)
        self.autostart_hint = _label(SETTINGS_AUTOSTART_UNAVAILABLE, "color: #666")
        self.read_only_box = QGroupBox(SETTINGS_READ_ONLY)
        self.read_only_layout = QVBoxLayout(self.read_only_box)
        self.read_only_labels: list[QLabel] = []
        self.folder_label = QLabel()
        self.open_folder_button = QPushButton(SETTINGS_OPEN_FOLDER)
        self.shipping_label = QLabel()
        self.shipping_summary = QLabel()
        self.open_shipping_button = QPushButton(SETTINGS_OPEN_SHIPPING_FILE)
        self.save_button = QPushButton(SETTINGS_SAVE)
        self.message_label = _label("", "")
        self.browser_box = QGroupBox(SETTINGS_BROWSER)
        self.browser_label = _label("", "")
        self.browser_label.show()
        self.browser_button = QPushButton(BROWSER_DOWNLOAD)
        self._progress_timer = QTimer(self)
        self._progress_timer.setInterval(PROGRESS_REFRESH_MS)
        self._progress_timer.timeout.connect(self._refresh_browser)

        layout = QVBoxLayout(self)
        layout.addWidget(self.cep_prompt)
        layout.addWidget(QLabel(SETTINGS_WORKSHOP_CEP))
        layout.addWidget(self.cep_edit)
        layout.addWidget(self.cep_error)
        layout.addWidget(QLabel(SETTINGS_RUN_TIMES))
        layout.addWidget(self.times_list)
        times_row = QHBoxLayout()
        times_row.addWidget(self.time_edit)
        times_row.addWidget(self.add_time_button)
        times_row.addWidget(self.remove_time_button)
        layout.addLayout(times_row)
        layout.addWidget(self.times_error)
        layout.addWidget(self.notifications_check)
        layout.addWidget(self.autostart_check)
        layout.addWidget(self.autostart_hint)
        layout.addWidget(self.read_only_box)
        layout.addWidget(QLabel(SETTINGS_DATA_FOLDER))
        folder_row = QHBoxLayout()
        folder_row.addWidget(self.folder_label, 1)
        folder_row.addWidget(self.open_folder_button)
        layout.addLayout(folder_row)
        layout.addWidget(QLabel(SETTINGS_SHIPPING_FILE))
        shipping_row = QHBoxLayout()
        shipping_row.addWidget(self.shipping_label, 1)
        shipping_row.addWidget(self.open_shipping_button)
        layout.addLayout(shipping_row)
        layout.addWidget(self.shipping_summary)
        browser_layout = QVBoxLayout(self.browser_box)
        browser_layout.addWidget(self.browser_label)
        browser_layout.addWidget(self.browser_button)
        layout.addWidget(self.browser_box)
        self.browser_box.setVisible(view_model.browser is not None)
        layout.addWidget(self.save_button)
        layout.addWidget(self.message_label)
        layout.addStretch(1)

        self.add_time_button.clicked.connect(self._add_time)
        self.remove_time_button.clicked.connect(self._remove_time)
        self.save_button.clicked.connect(self._save)
        self.open_folder_button.clicked.connect(lambda _checked=False: self._open(self._vm.data_directory))
        self.open_shipping_button.clicked.connect(lambda _checked=False: self._open(self._vm.shipping_file))
        self.browser_button.clicked.connect(self._download)
        view_model.add_listener(self.refresh)
        if view_model.browser is not None:
            view_model.browser.add_listener(self._refresh_browser)
        self.refresh()

    def typed_form(self) -> SettingsForm | None:
        base = self._vm.form
        if base is None:
            return None
        times = tuple(self.times_list.item(row).text() for row in range(self.times_list.count()))
        autostart = self.autostart_check.isChecked() if base.autostart is not None else None
        return replace(
            base,
            workshop_cep=self.cep_edit.text(),
            run_times=times,
            windows_notifications=self.notifications_check.isChecked(),
            autostart=autostart,
        )

    def refresh(self) -> None:
        overview = self._vm.overview
        if overview is not None and overview is not self._populated:
            self._populate(overview.form)
            self._populated = overview
            self._fill_static(overview.read_only, overview.data_directory, overview.shipping_file)
        self.cep_prompt.setVisible(self._vm.cep_prompt_visible)
        self.cep_error.setText(self._vm.problems.get("workshop_cep", ""))
        self.cep_error.setVisible("workshop_cep" in self._vm.problems)
        self.times_error.setText(self._vm.problems.get("run_times", ""))
        self.times_error.setVisible("run_times" in self._vm.problems)
        loaded = self._vm.form is not None
        self.save_button.setEnabled(loaded and self._vm.state != "saving")
        field_problems = {"workshop_cep", "run_times"} & set(self._vm.problems)
        self.message_label.setText(self._vm.message or "")
        self.message_label.setStyleSheet("color: #b00020" if self._vm.state == "error" else "color: #1f6f43")
        self.message_label.setVisible(bool(self._vm.message) and not (self._vm.state == "error" and field_problems))
        self._refresh_browser()

    def _populate(self, form: SettingsForm) -> None:
        self.cep_edit.setText(form.workshop_cep)
        self.times_list.clear()
        self.times_list.addItems(list(form.run_times))
        self.notifications_check.setChecked(form.windows_notifications)
        available = form.autostart is not None
        self.autostart_check.setEnabled(available)
        self.autostart_check.setChecked(bool(form.autostart))
        self.autostart_hint.setVisible(not available)
        self.shipping_summary.setText(
            SETTINGS_SHIPPING_SUMMARY.format(rules=form.shipping_rule_count, estimates=form.shipping_estimate_count)
        )

    def _fill_static(self, rows: tuple[tuple[str, str], ...], data_directory: Path, shipping_file: Path) -> None:
        for existing in self.read_only_labels:
            self.read_only_layout.removeWidget(existing)
            existing.deleteLater()
        self.read_only_labels = []
        for _name, text in rows:
            label = QLabel(text)
            self.read_only_labels.append(label)
            self.read_only_layout.addWidget(label)
        self.folder_label.setText(str(data_directory))
        self.shipping_label.setText(str(shipping_file))

    def _refresh_browser(self) -> None:
        browser = self._vm.browser
        if browser is None:
            return
        text = browser.text
        if browser.state == "downloading" and browser.progress:
            text = f"{text}\n{browser.progress}"
        self.browser_label.setText(text)
        self.browser_button.setEnabled(browser.state in ("pending", "failed"))
        self.browser_button.setText(BROWSER_RETRY if browser.state == "failed" else BROWSER_DOWNLOAD)
        self.browser_button.setVisible(browser.state != "done")
        if browser.state == "downloading":
            self._progress_timer.start()
        else:
            self._progress_timer.stop()

    def _add_time(self) -> None:
        text = self.time_edit.text().strip()
        if not text:
            return
        self.times_list.addItem(text)
        self.time_edit.clear()

    def _remove_time(self) -> None:
        row = self.times_list.currentRow()
        if row >= 0:
            self.times_list.takeItem(row)

    def _save(self) -> None:
        form = self.typed_form()
        if form is not None:
            self._vm.save(form)

    def _download(self) -> None:
        if self._vm.browser is not None:
            self._vm.browser.start()

    def _open(self, path: Path | None) -> None:
        if path is not None:
            self._open_path(path)


def _label(text: str, style: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    if style:
        label.setStyleSheet(style)
    label.hide()
    return label
