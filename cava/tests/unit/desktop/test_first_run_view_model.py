import json
from pathlib import Path
from typing import Any

import pytest

from cava.app.app_paths import AppPaths
from cava.app.settings_files import FileSettingsGateway
from cava.desktop.browser_port import Failed, Installed
from cava.desktop.dispatcher import ImmediateDispatcher
from cava.desktop.first_run_view_model import FirstRunServices, FirstRunViewModel
from cava.desktop.messages import CEP_INVALID, FIRST_RUN_SEED_FAILED
from tests.unit.desktop.test_browser_setup_view_model import FakeInstaller


class FakeAutostart:
    def __init__(self) -> None:
        self.enabled = False
        self.sets: list[bool] = []

    def is_enabled(self) -> bool:
        return self.enabled

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        self.sets.append(enabled)


def wizard(
    tmp_path: Path, installer: FakeInstaller | None = None, autostart: FakeAutostart | None = None
) -> tuple[FirstRunViewModel, AppPaths]:
    paths = AppPaths(tmp_path / "data")
    gateway = FileSettingsGateway(paths, autostart)
    services = FirstRunServices(gateway, installer, paths.data_directory)
    return FirstRunViewModel(services, ImmediateDispatcher()), paths


def written(paths: AppPaths, name: str) -> Any:
    return json.loads((paths.data_directory / name).read_text(encoding="utf-8"))


def walk_to_the_end(model: FirstRunViewModel) -> None:
    while not model.is_last:
        assert model.next() is True


def test_the_steps_without_a_browser_are_welcome_cep_options(tmp_path: Path) -> None:
    model, _ = wizard(tmp_path)

    assert model.steps == ("welcome", "cep", "options")
    assert model.browser is None


def test_the_steps_with_a_browser_add_the_download(tmp_path: Path) -> None:
    model, _ = wizard(tmp_path, FakeInstaller())

    assert model.steps == ("welcome", "cep", "browser", "options")
    assert model.browser is not None


def test_the_welcome_shows_the_data_folder(tmp_path: Path) -> None:
    model, paths = wizard(tmp_path)

    assert model.step == "welcome"
    assert model.data_directory == paths.data_directory


def test_the_defaults_are_notifications_on_and_autostart_off(tmp_path: Path) -> None:
    model, _ = wizard(tmp_path, autostart=FakeAutostart())

    assert model.windows_notifications is True
    assert model.autostart is False


def test_autostart_is_unavailable_without_an_adapter(tmp_path: Path) -> None:
    model, _ = wizard(tmp_path)

    assert model.autostart is None


def test_finishing_with_the_cep_skipped_seeds_the_three_files(tmp_path: Path) -> None:
    model, paths = wizard(tmp_path)
    walk_to_the_end(model)

    assert model.finish() is True

    assert model.finished is True
    assert written(paths, "shipping-settings.json") == {"workshop_cep": "", "rules": [], "estimates": []}
    assert written(paths, "monitoring-settings.json")["run_times"]
    assert written(paths, "alert-settings.json") == {"enabled_channels": ["windows"]}


def test_the_examples_made_up_fees_are_never_seeded(tmp_path: Path) -> None:
    model, paths = wizard(tmp_path)
    walk_to_the_end(model)
    model.finish()

    document = written(paths, "shipping-settings.json")

    assert document["rules"] == []
    assert document["estimates"] == []


def test_a_typed_cep_is_normalized_and_seeded(tmp_path: Path) -> None:
    model, paths = wizard(tmp_path)
    model.next()
    model.cep_text = "01310-100"
    walk_to_the_end(model)

    model.finish()

    assert written(paths, "shipping-settings.json")["workshop_cep"] == "01310100"


def test_an_invalid_cep_blocks_the_next_step_with_the_pt_br_message(tmp_path: Path) -> None:
    model, paths = wizard(tmp_path)
    model.next()
    model.cep_text = "abc"

    assert model.next() is False

    assert model.step == "cep"
    assert model.cep_error == CEP_INVALID == "O CEP deve ter 8 dígitos."
    assert not paths.data_directory.exists()


def test_fixing_the_cep_lets_the_wizard_go_on_and_clears_the_error(tmp_path: Path) -> None:
    model, _ = wizard(tmp_path)
    model.next()
    model.cep_text = "123"
    model.next()

    model.cep_text = "01310100"

    assert model.next() is True
    assert model.cep_error is None


def test_an_empty_cep_does_not_block(tmp_path: Path) -> None:
    model, _ = wizard(tmp_path)
    model.next()
    model.cep_text = ""

    assert model.next() is True


def test_finish_before_the_last_step_does_nothing(tmp_path: Path) -> None:
    model, paths = wizard(tmp_path)

    assert model.finish() is False

    assert model.finished is False
    assert not paths.data_directory.exists()


def test_next_on_the_last_step_does_not_move(tmp_path: Path) -> None:
    model, _ = wizard(tmp_path)
    walk_to_the_end(model)

    assert model.next() is False
    assert model.step == "options"


def test_back_returns_one_step_and_stops_at_the_first(tmp_path: Path) -> None:
    model, _ = wizard(tmp_path)
    model.next()

    model.back()
    model.back()

    assert model.step == "welcome"


def test_the_chosen_options_are_seeded(tmp_path: Path) -> None:
    autostart = FakeAutostart()
    model, paths = wizard(tmp_path, autostart=autostart)
    walk_to_the_end(model)
    model.windows_notifications = False
    model.autostart = True

    model.finish()

    assert written(paths, "alert-settings.json") == {"enabled_channels": []}
    assert autostart.sets == [True]


def test_autostart_stays_off_by_default_and_is_not_touched(tmp_path: Path) -> None:
    autostart = FakeAutostart()
    model, _ = wizard(tmp_path, autostart=autostart)
    walk_to_the_end(model)

    model.finish()

    assert autostart.sets == []


def test_a_write_failure_keeps_the_wizard_on_the_last_step_with_the_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    model, paths = wizard(tmp_path)
    walk_to_the_end(model)

    def failing(source: Any, destination: Any) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "replace", failing)

    assert model.finish() is False

    assert model.finished is False
    assert model.step == "options"
    assert model.error == FIRST_RUN_SEED_FAILED.format(
        reason="Não foi possível salvar as configurações: No space left on device"
    )
    assert not [path for path in paths.data_directory.iterdir() if path.suffix == ".json"]


def test_a_retry_after_a_failed_seed_succeeds_and_clears_the_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    model, _ = wizard(tmp_path)
    walk_to_the_end(model)
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (_ for _ in ()).throw(OSError(5, "I/O error")))
    model.finish()
    monkeypatch.setattr(os, "replace", real)

    assert model.finish() is True

    assert model.error is None


def test_the_download_in_the_wizard_runs_once_and_reports_done(tmp_path: Path) -> None:
    installer = FakeInstaller()
    model, _ = wizard(tmp_path, installer)
    assert model.browser is not None

    model.browser.start()

    assert model.browser.state == "done"
    assert installer.installs == 1


def test_with_chromium_already_there_the_wizard_starts_no_process(tmp_path: Path) -> None:
    installer = FakeInstaller(installed=True)
    model, _ = wizard(tmp_path, installer)
    assert model.browser is not None

    model.browser.start()

    assert installer.installs == 0
    assert model.browser.state == "done"


def test_a_failed_download_can_be_retried_or_skipped(tmp_path: Path) -> None:
    installer = FakeInstaller(outcome=Failed("sem rede"))
    model, paths = wizard(tmp_path, installer)
    assert model.browser is not None
    model.next()
    model.next()
    assert model.steps[model.index] == "browser"
    model.browser.start()
    assert model.browser.state == "failed"

    assert model.next() is True
    assert model.steps[model.index] == "options"
    model.finish()

    assert model.finished is True
    assert (paths.data_directory / "shipping-settings.json").exists()


def test_a_retry_after_a_failed_download_can_succeed(tmp_path: Path) -> None:
    installer = FakeInstaller(outcome=Failed("sem rede"))
    model, _ = wizard(tmp_path, installer)
    assert model.browser is not None
    model.browser.start()
    installer.outcome = Installed()

    model.browser.start()

    assert model.browser.state == "done"


def test_cancelling_the_download_signals_the_installer_and_is_safe_without_a_browser(tmp_path: Path) -> None:
    held: list[Any] = []

    class Held:
        def run_in_background(self, work: Any, on_done: Any) -> None:
            held.append((work, on_done))

    installer = FakeInstaller()
    paths = AppPaths(tmp_path)
    model = FirstRunViewModel(FirstRunServices(FileSettingsGateway(paths), installer, paths.data_directory), Held())
    assert model.browser is not None
    model.browser.start()
    seen: list[bool] = []
    installer.on_install = lambda cancel: seen.append(cancel.is_set())

    model.cancel_download()
    work, done = held[0]
    done(work())

    assert seen == [True]
    wizard(tmp_path / "other")[0].cancel_download()


def test_closing_before_the_end_writes_no_settings_file(tmp_path: Path) -> None:
    model, paths = wizard(tmp_path)
    model.next()
    model.cep_text = "01310100"

    model.cancel_download()

    assert model.finished is False
    assert not paths.data_directory.exists()


def test_listeners_hear_every_step(tmp_path: Path) -> None:
    model, _ = wizard(tmp_path)
    heard: list[str] = []
    model.add_listener(lambda: heard.append(model.step))

    model.next()
    model.back()

    assert heard == ["cep", "welcome"]
