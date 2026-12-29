from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QLineEdit

from cava.desktop.browser_port import Failed
from cava.desktop.browser_setup_view_model import BrowserSetupViewModel
from cava.desktop.dispatcher import ImmediateDispatcher
from cava.desktop.messages import (
    BAD_RUN_TIME,
    BROWSER_DOWNLOAD,
    BROWSER_RETRY,
    CEP_EMPTY_PROMPT,
    CEP_INVALID,
    NO_RUN_TIMES,
    SETTINGS_SAVED,
)
from cava.desktop.qt.settings_widget import SettingsWidget
from cava.desktop.settings_port import SettingsForm, SettingsOverview
from cava.desktop.settings_view_model import SettingsViewModel
from tests.unit.desktop.test_browser_setup_view_model import FakeInstaller
from tests.unit.desktop.test_settings_view_model import FakeGateway


def an_overview(
    cep: str = "01310100", times: tuple[str, ...] = ("09:00", "21:30"), autostart: bool | None = False
) -> SettingsOverview:
    form = SettingsForm(cep, times, True, autostart, 2, 1)
    rows = (
        ("list_cheaper", "Alerta de lista mais barata: 3%"),
        ("kafka", "Kafka: desativado (disponível a partir do marco M7)"),
    )
    return SettingsOverview(form, Path("data"), Path("data") / "shipping-settings.json", rows)


class Screen:
    def __init__(
        self, overview: SettingsOverview | None = None, installer: FakeInstaller | None = None, load: bool = True
    ) -> None:
        self.gateway = FakeGateway(overview or an_overview())
        self.browser = None if installer is None else BrowserSetupViewModel(installer, ImmediateDispatcher())
        self.model = SettingsViewModel(self.gateway, ImmediateDispatcher(), self.browser)
        self.opened: list[Path] = []
        self.widget = SettingsWidget(self.model, open_path=self.opened.append)
        if load:
            self.model.load()

    def shown(self, label: QLabel | QLineEdit | Any) -> bool:
        return not label.isHidden()


@pytest.fixture
def screen(qapp: QApplication) -> Screen:
    return Screen()


def test_an_empty_cep_shows_the_prompt(qapp: QApplication) -> None:
    empty = Screen(an_overview(cep=""))

    assert empty.shown(empty.widget.cep_prompt)
    assert (
        empty.widget.cep_prompt.text()
        == CEP_EMPTY_PROMPT
        == "O CEP da oficina está vazio. Preencha para cotar o frete nos sites."
    )


def test_a_filled_cep_hides_the_prompt_and_fills_the_field(screen: Screen) -> None:
    assert not screen.shown(screen.widget.cep_prompt)
    assert screen.widget.cep_edit.text() == "01310100"
    assert screen.widget.cep_edit.placeholderText() == "00000-000"


def test_the_run_times_the_channel_and_the_summary_are_filled(screen: Screen) -> None:
    widget = screen.widget

    assert [widget.times_list.item(row).text() for row in range(widget.times_list.count())] == ["09:00", "21:30"]
    assert widget.notifications_check.isChecked() is True
    assert widget.notifications_check.text() == "Notificações do Windows"
    assert widget.shipping_summary.text() == "2 regras, 1 estimativas"
    assert widget.folder_label.text() == str(Path("data"))
    assert widget.shipping_label.text() == str(Path("data") / "shipping-settings.json")


def test_before_the_load_ends_save_is_disabled(qapp: QApplication) -> None:
    unloaded = Screen(load=False)

    assert unloaded.widget.save_button.isEnabled() is False
    assert unloaded.widget.typed_form() is None


def test_typing_letters_and_saving_writes_nothing_and_shows_the_cep_message(screen: Screen) -> None:
    screen.widget.cep_edit.setText("abc")

    screen.widget.save_button.click()

    assert screen.gateway.saved == []
    assert screen.shown(screen.widget.cep_error)
    assert screen.widget.cep_error.text() == CEP_INVALID == "O CEP deve ter 8 dígitos."


def test_valid_values_reach_the_gateway_normalized_and_the_confirmation_shows(screen: Screen) -> None:
    widget = screen.widget
    widget.cep_edit.setText("30130-010")
    widget.time_edit.setText("07:45")
    widget.add_time_button.click()
    widget.notifications_check.setChecked(False)

    widget.save_button.click()

    assert len(screen.gateway.saved) == 1
    saved = screen.gateway.saved[0]
    assert saved.workshop_cep == "30130010"
    assert saved.run_times == ("09:00", "21:30", "07:45")
    assert saved.windows_notifications is False
    assert screen.shown(widget.message_label)
    assert widget.message_label.text() == SETTINGS_SAVED
    assert not screen.shown(widget.cep_error)


def test_saving_an_empty_cep_is_allowed_and_the_prompt_shows(screen: Screen) -> None:
    screen.widget.cep_edit.setText("")

    screen.widget.save_button.click()

    assert screen.gateway.saved[0].workshop_cep == ""
    assert screen.shown(screen.widget.cep_prompt)


def test_zero_run_times_show_the_pt_br_message(screen: Screen) -> None:
    screen.widget.times_list.clear()

    screen.widget.save_button.click()

    assert screen.gateway.saved == []
    assert screen.shown(screen.widget.times_error)
    assert screen.widget.times_error.text() == NO_RUN_TIMES == "Informe ao menos um horário (HH:MM)."


def test_a_time_typed_without_the_leading_zero_is_refused(screen: Screen) -> None:
    screen.widget.times_list.clear()
    screen.widget.time_edit.setText("8:00")
    screen.widget.add_time_button.click()

    screen.widget.save_button.click()

    assert screen.gateway.saved == []
    assert screen.widget.times_error.text() == BAD_RUN_TIME == "Horário inválido: use HH:MM, de 00:00 a 23:59."


def test_adding_a_blank_time_adds_nothing_and_adding_clears_the_box(screen: Screen) -> None:
    widget = screen.widget
    widget.time_edit.setText("   ")
    widget.add_time_button.click()
    assert widget.times_list.count() == 2

    widget.time_edit.setText("10:00")
    widget.add_time_button.click()

    assert widget.times_list.count() == 3
    assert widget.time_edit.text() == ""


def test_removing_the_selected_time_and_removing_with_no_selection(screen: Screen) -> None:
    widget = screen.widget
    widget.times_list.setCurrentRow(-1)
    widget.remove_time_button.click()
    assert widget.times_list.count() == 2

    widget.times_list.setCurrentRow(0)
    widget.remove_time_button.click()

    assert [widget.times_list.item(row).text() for row in range(widget.times_list.count())] == ["21:30"]


def test_the_open_buttons_go_through_the_injected_callable(screen: Screen) -> None:
    screen.widget.open_folder_button.click()
    screen.widget.open_shipping_button.click()

    assert screen.opened == [Path("data"), Path("data") / "shipping-settings.json"]


def test_the_open_buttons_do_nothing_before_the_load(qapp: QApplication) -> None:
    unloaded = Screen(load=False)

    unloaded.widget.open_folder_button.click()

    assert unloaded.opened == []


def test_the_read_only_rows_are_labels_not_inputs_and_the_kafka_row_says_desativado(screen: Screen) -> None:
    widget = screen.widget
    texts = [label.text() for label in widget.read_only_labels]

    assert "Kafka: desativado (disponível a partir do marco M7)" in texts
    assert texts[0] == "Alerta de lista mais barata: 3%"
    assert widget.read_only_box.findChildren(QLineEdit) == []
    assert widget.read_only_box.findChildren(QCheckBox) == []
    assert widget.read_only_box.title() == "Valores fixos"


def test_reloading_does_not_duplicate_the_read_only_rows(screen: Screen) -> None:
    screen.model.load()

    assert len(screen.widget.read_only_labels) == 2


def test_an_unavailable_autostart_is_disabled_with_a_hint(qapp: QApplication) -> None:
    unavailable = Screen(an_overview(autostart=None))

    assert unavailable.widget.autostart_check.isEnabled() is False
    assert unavailable.shown(unavailable.widget.autostart_hint)
    assert unavailable.widget.typed_form().autostart is None  # type: ignore[union-attr]


def test_an_available_autostart_is_enabled_and_travels_with_the_form(qapp: QApplication) -> None:
    available = Screen(an_overview(autostart=True))

    assert available.widget.autostart_check.isEnabled() is True
    assert available.widget.autostart_check.isChecked() is True
    assert not available.shown(available.widget.autostart_hint)
    available.widget.autostart_check.setChecked(False)
    available.widget.save_button.click()
    assert available.gateway.saved[0].autostart is False


def test_a_refused_save_shows_the_gateway_message_in_red(qapp: QApplication) -> None:
    from cava.desktop.settings_port import FieldProblem, NotSaved

    refused = Screen()
    refused.gateway.outcome = NotSaved((FieldProblem("general", "Não foi possível salvar as configurações: x"),))

    refused.widget.save_button.click()

    assert refused.shown(refused.widget.message_label)
    assert refused.widget.message_label.text() == "Não foi possível salvar as configurações: x"


def test_a_load_that_fails_shows_the_message_and_keeps_save_disabled(qapp: QApplication) -> None:
    broken = Screen(load=False)
    broken.gateway.fail_with = OSError("gone")

    broken.model.load()

    assert broken.widget.save_button.isEnabled() is False
    assert "gone" in broken.widget.message_label.text()


def test_without_a_browser_the_browser_group_is_hidden(screen: Screen) -> None:
    assert screen.widget.browser_box.isHidden()


def test_with_chromium_missing_the_group_offers_the_download_and_starts_it(qapp: QApplication) -> None:
    installer = FakeInstaller()
    missing = Screen(installer=installer)

    assert not missing.widget.browser_box.isHidden()
    assert missing.widget.browser_button.text() == BROWSER_DOWNLOAD == "Baixar o navegador"
    assert missing.widget.browser_button.isEnabled()

    missing.widget.browser_button.click()

    assert installer.installs == 1
    assert missing.widget.browser_button.isHidden()
    assert "instalado" in missing.widget.browser_label.text()


def test_a_failed_download_offers_tentar_novamente(qapp: QApplication) -> None:
    failing = Screen(installer=FakeInstaller(outcome=Failed("Sem conexão. Verifique a internet e tente novamente.")))

    failing.widget.browser_button.click()

    assert failing.widget.browser_button.text() == BROWSER_RETRY == "Tentar novamente"
    assert failing.widget.browser_button.isEnabled()
    assert "Sem conexão" in failing.widget.browser_label.text()


def test_with_chromium_installed_no_download_button_shows_and_no_process_starts(qapp: QApplication) -> None:
    installer = FakeInstaller(installed=True)
    installed = Screen(installer=installer)

    assert installed.widget.browser_button.isHidden()
    assert installer.installs == 0


def test_the_typed_form_keeps_the_counts_of_the_loaded_form(screen: Screen) -> None:
    typed = screen.widget.typed_form()

    assert typed is not None
    assert typed == replace(an_overview().form)
