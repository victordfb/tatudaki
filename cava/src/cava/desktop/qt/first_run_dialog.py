from PySide6.QtCore import QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from cava.desktop.dispatcher import Dispatcher
from cava.desktop.first_run_view_model import FirstRunServices, FirstRunViewModel
from cava.desktop.messages import (
    BROWSER_DOWNLOAD_NOW,
    BROWSER_RETRY,
    BROWSER_SKIP,
    FIRST_RUN_BACK,
    FIRST_RUN_BROWSER_HELP,
    FIRST_RUN_CEP_HELP,
    FIRST_RUN_FINISH,
    FIRST_RUN_NEXT,
    FIRST_RUN_OPTIONS_HELP,
    FIRST_RUN_TITLE,
    FIRST_RUN_WELCOME,
    SETTINGS_AUTOSTART,
    SETTINGS_AUTOSTART_UNAVAILABLE,
    SETTINGS_CEP_PLACEHOLDER,
    SETTINGS_WINDOWS_NOTIFICATIONS,
    SETTINGS_WORKSHOP_CEP,
)
from cava.desktop.qt.qt_dispatcher import QtDispatcher

PROGRESS_REFRESH_MS = 500


class FirstRunDialog(QDialog):
    """The first-run wizard, thin over `FirstRunViewModel`; closing it with X before the end cancels everything."""

    def __init__(self, view_model: FirstRunViewModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._vm = view_model
        self.setWindowTitle(FIRST_RUN_TITLE)
        self.setModal(True)
        self.resize(560, 360)
        self.pages = QStackedWidget()
        self.welcome_label = _wrapped(FIRST_RUN_WELCOME)
        self.folder_label = QLabel(str(view_model.data_directory))
        self.folder_label.setWordWrap(True)
        self.cep_edit = QLineEdit()
        self.cep_edit.setPlaceholderText(SETTINGS_CEP_PLACEHOLDER)
        self.cep_error = _wrapped("")
        self.cep_error.setStyleSheet("color: #b00020")
        self.browser_label = _wrapped("")
        self.download_button = QPushButton(BROWSER_DOWNLOAD_NOW)
        self.skip_button = QPushButton(BROWSER_SKIP)
        self.notifications_check = QCheckBox(SETTINGS_WINDOWS_NOTIFICATIONS)
        self.notifications_check.setChecked(view_model.windows_notifications)
        self.autostart_check = QCheckBox(SETTINGS_AUTOSTART)
        self.autostart_check.setChecked(bool(view_model.autostart))
        self.autostart_check.setEnabled(view_model.autostart is not None)
        self.autostart_hint = _wrapped(SETTINGS_AUTOSTART_UNAVAILABLE)
        self.error_label = _wrapped("")
        self.error_label.setStyleSheet("color: #b00020")
        self.back_button = QPushButton(FIRST_RUN_BACK)
        self.next_button = QPushButton(FIRST_RUN_NEXT)
        self.finish_button = QPushButton(FIRST_RUN_FINISH)

        self._pages = {
            "welcome": self._page(self.welcome_label, self.folder_label),
            "cep": self._page(
                _wrapped(FIRST_RUN_CEP_HELP), QLabel(SETTINGS_WORKSHOP_CEP), self.cep_edit, self.cep_error
            ),
            "browser": self._page(
                _wrapped(FIRST_RUN_BROWSER_HELP), self.browser_label, self.download_button, self.skip_button
            ),
            "options": self._page(
                _wrapped(FIRST_RUN_OPTIONS_HELP),
                self.notifications_check,
                self.autostart_check,
                self.autostart_hint,
                self.error_label,
            ),
        }
        for step in view_model.steps:
            self.pages.addWidget(self._pages[step])
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.back_button)
        buttons.addWidget(self.next_button)
        buttons.addWidget(self.finish_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.pages, 1)
        layout.addLayout(buttons)

        self.back_button.clicked.connect(lambda _checked=False: view_model.back())
        self.next_button.clicked.connect(self._next)
        self.finish_button.clicked.connect(self._finish)
        self.download_button.clicked.connect(self._download)
        self.skip_button.clicked.connect(self._next)
        self._progress_timer = QTimer(self)
        self._progress_timer.setInterval(PROGRESS_REFRESH_MS)
        self._progress_timer.timeout.connect(self.refresh)
        view_model.add_listener(self.refresh)
        if view_model.browser is not None:
            view_model.browser.add_listener(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        vm = self._vm
        self.pages.setCurrentIndex(vm.index)
        self.back_button.setVisible(vm.index > 0)
        self.next_button.setVisible(not vm.is_last)
        self.finish_button.setVisible(vm.is_last)
        self.cep_error.setText(vm.cep_error or "")
        self.cep_error.setVisible(vm.cep_error is not None)
        self.autostart_hint.setVisible(vm.autostart is None)
        self.error_label.setText(vm.error or "")
        self.error_label.setVisible(vm.error is not None)
        browser = vm.browser
        downloading = browser is not None and browser.state == "downloading"
        if browser is not None:
            text = browser.text
            if downloading and browser.progress:
                text = f"{text}\n{browser.progress}"
            self.browser_label.setText(text)
            self.download_button.setEnabled(browser.state in ("pending", "failed"))
            self.download_button.setText(BROWSER_RETRY if browser.state == "failed" else BROWSER_DOWNLOAD_NOW)
            self.download_button.setVisible(browser.state != "done")
            self.skip_button.setVisible(browser.state in ("pending", "failed"))
        self.next_button.setEnabled(not downloading)
        self.back_button.setEnabled(not downloading)
        if downloading:
            self._progress_timer.start()
        else:
            self._progress_timer.stop()

    def reject(self) -> None:
        self._vm.cancel_download()
        super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        self._vm.cancel_download()
        super().closeEvent(event)

    def _next(self) -> None:
        self._vm.cep_text = self.cep_edit.text()
        self._vm.next()

    def _finish(self) -> None:
        self._vm.windows_notifications = self.notifications_check.isChecked()
        if self._vm.autostart is not None:
            self._vm.autostart = self.autostart_check.isChecked()
        if self._vm.finish():
            self.accept()

    def _download(self) -> None:
        if self._vm.browser is not None:
            self._vm.browser.start()

    @staticmethod
    def _page(*widgets: QWidget) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        for widget in widgets:
            column.addWidget(widget)
        column.addStretch(1)
        return page


def _wrapped(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    return label


def run(services: FirstRunServices, dispatcher: Dispatcher | None = None) -> bool:
    """Runs the wizard modally; True when it was finished, False when it was closed before the end."""
    existing = QApplication.instance()
    application = existing if isinstance(existing, QApplication) else QApplication([])
    qt_dispatcher = QtDispatcher()
    view_model = FirstRunViewModel(services, qt_dispatcher if dispatcher is None else dispatcher)
    dialog = FirstRunDialog(view_model)
    dialog.exec()
    view_model.cancel_download()
    qt_dispatcher.wait_for_done(10000)
    application.processEvents()
    return view_model.finished
