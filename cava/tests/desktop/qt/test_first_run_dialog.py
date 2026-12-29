import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QDialog

from cava.app.app_paths import AppPaths
from cava.app.settings_files import FileSettingsGateway
from cava.desktop.browser_port import Failed
from cava.desktop.dispatcher import ImmediateDispatcher
from cava.desktop.first_run_view_model import FirstRunServices, FirstRunViewModel
from cava.desktop.messages import BROWSER_DOWNLOAD_NOW, BROWSER_RETRY, BROWSER_SKIP, CEP_INVALID, FIRST_RUN_TITLE
from cava.desktop.qt import first_run_dialog
from cava.desktop.qt.first_run_dialog import FirstRunDialog
from tests.unit.desktop.test_browser_setup_view_model import FakeInstaller, HeldDispatcher


class Wizard:
    def __init__(self, tmp_path: Path, installer: FakeInstaller | None = None, dispatcher: Any = None) -> None:
        self.paths = AppPaths(tmp_path / "data")
        services = FirstRunServices(FileSettingsGateway(self.paths), installer, self.paths.data_directory)
        self.model = FirstRunViewModel(services, dispatcher or ImmediateDispatcher())
        self.dialog = FirstRunDialog(self.model)

    def page(self) -> int:
        return self.dialog.pages.currentIndex()

    def shown(self, widget: Any) -> bool:
        return not widget.isHidden()

    def settings_files(self) -> list[str]:
        if not self.paths.data_directory.exists():
            return []
        return sorted(path.name for path in self.paths.data_directory.glob("*.json"))


@pytest.fixture
def wizard(qapp: QApplication, tmp_path: Path) -> Wizard:
    return Wizard(tmp_path)


def go_to_the_download_page(packaged: Wizard) -> None:
    packaged.dialog.next_button.click()
    packaged.dialog.next_button.click()
    assert packaged.page() == 2


def test_the_dialog_is_modal_titled_in_pt_br_and_starts_on_the_welcome_with_the_folder(wizard: Wizard) -> None:
    assert wizard.dialog.isModal()
    assert wizard.dialog.windowTitle() == FIRST_RUN_TITLE == "Bem-vindo ao Cava"
    assert wizard.page() == 0
    assert wizard.dialog.folder_label.text() == str(wizard.paths.data_directory)
    assert wizard.dialog.back_button.isHidden()
    assert wizard.shown(wizard.dialog.next_button)
    assert wizard.dialog.finish_button.isHidden()


def test_next_walks_welcome_cep_options_and_the_last_step_offers_concluir(wizard: Wizard) -> None:
    wizard.dialog.next_button.click()
    assert wizard.page() == 1
    assert wizard.shown(wizard.dialog.back_button)
    wizard.dialog.next_button.click()

    assert wizard.page() == 2
    assert wizard.dialog.next_button.isHidden()
    assert wizard.shown(wizard.dialog.finish_button)
    assert wizard.dialog.finish_button.text() == "Concluir"


def test_back_returns_to_the_previous_page(wizard: Wizard) -> None:
    wizard.dialog.next_button.click()

    wizard.dialog.back_button.click()

    assert wizard.page() == 0


def test_an_invalid_cep_blocks_proximo_with_the_pt_br_message_and_writes_nothing(wizard: Wizard) -> None:
    wizard.dialog.next_button.click()
    wizard.dialog.cep_edit.setText("abc")

    wizard.dialog.next_button.click()

    assert wizard.page() == 1
    assert wizard.shown(wizard.dialog.cep_error)
    assert wizard.dialog.cep_error.text() == CEP_INVALID == "O CEP deve ter 8 dígitos."
    assert wizard.settings_files() == []


def test_a_fixed_cep_goes_on_and_hides_the_error(wizard: Wizard) -> None:
    wizard.dialog.next_button.click()
    wizard.dialog.cep_edit.setText("123")
    wizard.dialog.next_button.click()

    wizard.dialog.cep_edit.setText("01310-100")
    wizard.dialog.next_button.click()

    assert wizard.page() == 2
    assert wizard.dialog.cep_error.isHidden()


def test_skipping_the_cep_and_finishing_seeds_the_files_and_accepts_the_dialog(wizard: Wizard) -> None:
    wizard.dialog.next_button.click()
    wizard.dialog.next_button.click()

    wizard.dialog.finish_button.click()

    assert wizard.dialog.result() == QDialog.DialogCode.Accepted
    assert wizard.model.finished is True
    assert wizard.settings_files() == ["alert-settings.json", "monitoring-settings.json", "shipping-settings.json"]
    shipping = json.loads(wizard.paths.shipping_settings.read_text(encoding="utf-8"))
    assert shipping == {"workshop_cep": "", "rules": [], "estimates": []}


def test_the_typed_cep_and_the_options_are_seeded(wizard: Wizard) -> None:
    wizard.dialog.next_button.click()
    wizard.dialog.cep_edit.setText("01310-100")
    wizard.dialog.next_button.click()
    wizard.dialog.notifications_check.setChecked(False)

    wizard.dialog.finish_button.click()

    shipping = json.loads(wizard.paths.shipping_settings.read_text(encoding="utf-8"))
    alerts = json.loads(wizard.paths.alert_settings.read_text(encoding="utf-8"))
    assert shipping["workshop_cep"] == "01310100"
    assert alerts == {"enabled_channels": []}


def test_options_default_to_notifications_on_and_autostart_unavailable_here(wizard: Wizard) -> None:
    assert wizard.dialog.notifications_check.isChecked() is True
    assert wizard.dialog.autostart_check.isChecked() is False
    assert wizard.dialog.autostart_check.isEnabled() is False
    assert wizard.shown(wizard.dialog.autostart_hint)


def test_closing_with_x_before_the_end_writes_nothing_and_does_not_accept(wizard: Wizard) -> None:
    wizard.dialog.next_button.click()
    wizard.dialog.cep_edit.setText("01310100")

    wizard.dialog.close()

    assert wizard.model.finished is False
    assert wizard.dialog.result() != QDialog.DialogCode.Accepted
    assert wizard.settings_files() == []


def test_a_write_failure_keeps_the_dialog_open_on_the_last_step_with_the_reason(
    wizard: Wizard, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    wizard.dialog.next_button.click()
    wizard.dialog.next_button.click()

    def failing(source: Any, destination: Any) -> None:
        raise OSError(13, "Access denied")

    monkeypatch.setattr(os, "replace", failing)

    wizard.dialog.finish_button.click()

    assert wizard.dialog.result() != QDialog.DialogCode.Accepted
    assert wizard.page() == 2
    assert wizard.shown(wizard.dialog.error_label)
    assert "Não foi possível salvar as configurações" in wizard.dialog.error_label.text()
    assert "Access denied" in wizard.dialog.error_label.text()


def test_without_a_browser_installer_the_wizard_has_three_pages(wizard: Wizard) -> None:
    assert wizard.dialog.pages.count() == 3


def test_with_a_browser_installer_the_wizard_has_the_download_page_between_cep_and_options(
    qapp: QApplication, tmp_path: Path
) -> None:
    packaged = Wizard(tmp_path, FakeInstaller())

    assert packaged.dialog.pages.count() == 4
    go_to_the_download_page(packaged)
    assert packaged.dialog.download_button.text() == BROWSER_DOWNLOAD_NOW == "Baixar agora"
    assert packaged.dialog.skip_button.text() == BROWSER_SKIP == "Pular por enquanto"


def test_download_now_runs_the_installer_once_and_reports_it(qapp: QApplication, tmp_path: Path) -> None:
    installer = FakeInstaller()
    packaged = Wizard(tmp_path, installer)
    go_to_the_download_page(packaged)

    packaged.dialog.download_button.click()

    assert installer.installs == 1
    assert packaged.model.browser is not None
    assert packaged.model.browser.state == "done"
    assert packaged.dialog.download_button.isHidden()
    assert "instalado" in packaged.dialog.browser_label.text()


def test_a_failed_download_offers_tentar_novamente_and_pular_por_enquanto(qapp: QApplication, tmp_path: Path) -> None:
    installer = FakeInstaller(outcome=Failed("Sem conexão. Verifique a internet e tente novamente."))
    packaged = Wizard(tmp_path, installer)
    go_to_the_download_page(packaged)

    packaged.dialog.download_button.click()

    assert packaged.dialog.download_button.text() == BROWSER_RETRY == "Tentar novamente"
    assert packaged.dialog.download_button.isEnabled()
    assert packaged.shown(packaged.dialog.skip_button)
    assert "Sem conexão" in packaged.dialog.browser_label.text()

    packaged.dialog.skip_button.click()

    assert packaged.page() == 3
    packaged.dialog.finish_button.click()
    assert packaged.model.finished is True


def test_with_chromium_already_installed_no_download_is_offered_or_started(qapp: QApplication, tmp_path: Path) -> None:
    installer = FakeInstaller(installed=True)
    packaged = Wizard(tmp_path, installer)

    assert packaged.dialog.download_button.isHidden()
    assert installer.installs == 0


def test_while_downloading_next_and_back_are_blocked(qapp: QApplication, tmp_path: Path) -> None:
    held = HeldDispatcher()
    packaged = Wizard(tmp_path, FakeInstaller(), dispatcher=held)
    go_to_the_download_page(packaged)

    packaged.dialog.download_button.click()

    assert packaged.model.browser is not None
    assert packaged.model.browser.state == "downloading"
    assert packaged.dialog.next_button.isEnabled() is False
    assert packaged.dialog.back_button.isEnabled() is False
    assert packaged.dialog.download_button.isEnabled() is False
    held.run_all()
    assert packaged.dialog.next_button.isEnabled() is True


@pytest.mark.parametrize("how", ["close", "reject"])
def test_closing_while_downloading_cancels_the_download(qapp: QApplication, tmp_path: Path, how: str) -> None:
    installer = FakeInstaller()
    held = HeldDispatcher()
    packaged = Wizard(tmp_path, installer, dispatcher=held)
    go_to_the_download_page(packaged)
    packaged.dialog.download_button.click()
    seen: list[bool] = []
    installer.on_install = lambda cancel: seen.append(cancel.is_set())

    getattr(packaged.dialog, how)()
    held.run_all()

    assert seen == [True]
    assert packaged.settings_files() == []


def test_run_returns_false_and_writes_nothing_when_the_dialog_is_closed(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AppPaths(tmp_path / "data")
    services = FirstRunServices(FileSettingsGateway(paths), None, paths.data_directory)
    monkeypatch.setattr(FirstRunDialog, "exec", lambda self: self.close())

    assert first_run_dialog.run(services, ImmediateDispatcher()) is False

    assert not paths.shipping_settings.exists()


def test_run_returns_true_when_the_wizard_is_finished(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AppPaths(tmp_path / "data")
    services = FirstRunServices(FileSettingsGateway(paths), None, paths.data_directory)

    def drive(self: FirstRunDialog) -> int:
        self.next_button.click()
        self.next_button.click()
        self.finish_button.click()
        return int(self.result())

    monkeypatch.setattr(FirstRunDialog, "exec", drive)

    assert first_run_dialog.run(services, ImmediateDispatcher()) is True

    assert paths.shipping_settings.is_file()
