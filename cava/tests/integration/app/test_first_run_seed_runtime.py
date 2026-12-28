from dataclasses import replace
from pathlib import Path

from cava.app.app_paths import AppPaths
from cava.app.desktop_launch import build_desktop_runtime
from cava.app.settings_files import FileSettingsGateway
from cava.core.planning.application.queries.list_plans import ListPlans
from cava.core.shared_kernel.result import Ok
from cava.desktop.dispatcher import ImmediateDispatcher
from cava.desktop.first_run_view_model import FirstRunServices, FirstRunViewModel
from cava.desktop.runtime import DesktopRuntime
from cava.desktop.settings_port import Saved
from tests.desktop_world import a_clock


def finish_the_wizard(paths: AppPaths, cep: str) -> None:
    services = FirstRunServices(FileSettingsGateway(paths), None, paths.data_directory)
    wizard = FirstRunViewModel(services, ImmediateDispatcher())
    wizard.next()
    wizard.cep_text = cep
    wizard.next()
    assert wizard.finish() is True


def runtime_in(paths: AppPaths) -> DesktopRuntime:
    return build_desktop_runtime(paths, clock=a_clock(), platform="linux", operator="victor", frozen=False)


def test_a_wizard_that_skipped_the_cep_leaves_a_runtime_that_plans_without_quotes_and_asks_for_the_cep(
    tmp_path: Path,
) -> None:
    paths = AppPaths(tmp_path / "data")
    finish_the_wizard(paths, "")

    runtime = runtime_in(paths)

    assert runtime.settings_problems == ()
    assert runtime.planning_enabled is True
    assert runtime.workshop_cep_missing is True
    assert runtime.mediator.send(ListPlans()) == Ok(())
    assert runtime.settings is not None
    assert runtime.settings.load().form.workshop_cep == ""


def test_a_wizard_that_took_a_cep_leaves_a_runtime_with_quotes(tmp_path: Path) -> None:
    paths = AppPaths(tmp_path / "data")
    finish_the_wizard(paths, "01310-100")

    runtime = runtime_in(paths)

    assert runtime.workshop_cep_missing is False
    assert runtime.settings is not None
    assert runtime.settings.load().form.workshop_cep == "01310100"


def test_filling_the_cep_in_settings_and_restarting_removes_the_notice(tmp_path: Path) -> None:
    paths = AppPaths(tmp_path / "data")
    finish_the_wizard(paths, "")
    first = runtime_in(paths)
    assert first.settings is not None
    form = first.settings.load().form

    assert first.settings.save(replace(form, workshop_cep="01310-100")) == Saved()

    assert first.workshop_cep_missing is True
    assert runtime_in(paths).workshop_cep_missing is False
