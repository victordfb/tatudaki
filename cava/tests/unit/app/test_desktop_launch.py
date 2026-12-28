import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from cava.app.desktop_launch import (
    ALERT_FILE,
    MONITORING_FILE,
    SHIPPING_FILE,
    AppPaths,
    build_desktop_runtime,
    main,
    resolve_app_paths,
)
from cava.core.planning.application.queries.list_plans import ListPlans
from cava.core.shared_kernel.result import Ok
from cava.desktop import DesktopUnavailable
from cava.desktop.runtime import DesktopRuntime
from tests.desktop_world import a_clock

VALID_SHIPPING: dict[str, Any] = {
    "workshop_cep": "01310100",
    "rules": [{"source": "Pichau", "fee_per_order": "29.90", "free_from": "500.00"}],
    "estimates": [],
}

SRC = Path(__file__).parents[3] / "src" / "cava"


def runtime_in(directory: Path) -> DesktopRuntime:
    return build_desktop_runtime(AppPaths(directory), clock=a_clock(), platform="linux", operator="victor")


def test_cava_home_wins_over_everything() -> None:
    env = {"CAVA_HOME": str(Path("data") / "x"), "LOCALAPPDATA": "C:/Users/v/AppData/Local"}
    assert resolve_app_paths(env, "win32", Path("home")).data_directory == Path("data") / "x"


def test_windows_uses_local_app_data() -> None:
    env = {"LOCALAPPDATA": "C:/Users/v/AppData/Local"}
    assert resolve_app_paths(env, "win32", Path("home")).data_directory == Path("C:/Users/v/AppData/Local") / "Cava"


def test_windows_without_local_app_data_falls_back_to_the_home() -> None:
    expected = Path("home") / "AppData" / "Local" / "Cava"
    assert resolve_app_paths({}, "win32", Path("home")).data_directory == expected


def test_other_platforms_use_the_local_share_folder() -> None:
    expected = Path("home") / ".local" / "share" / "cava"
    assert resolve_app_paths({}, "linux", Path("home")).data_directory == expected
    assert resolve_app_paths({}, "darwin", Path("home")).data_directory == expected


def test_an_empty_cava_home_is_ignored() -> None:
    expected = Path("home") / ".local" / "share" / "cava"
    assert resolve_app_paths({"CAVA_HOME": ""}, "linux", Path("home")).data_directory == expected


def test_local_app_data_is_ignored_off_windows() -> None:
    env = {"LOCALAPPDATA": "C:/x"}
    assert resolve_app_paths(env, "linux", Path("home")).data_directory == Path("home") / ".local" / "share" / "cava"


def test_the_files_live_in_the_data_folder() -> None:
    paths = AppPaths(Path("data"))
    assert paths.database == Path("data") / "cava.db"
    assert paths.browser_profiles == Path("data") / "browser-profiles"
    assert paths.monitoring_settings == Path("data") / MONITORING_FILE == Path("data") / "monitoring-settings.json"
    assert paths.alert_settings == Path("data") / ALERT_FILE == Path("data") / "alert-settings.json"
    assert paths.shipping_settings == Path("data") / SHIPPING_FILE == Path("data") / "shipping-settings.json"


def test_no_settings_files_builds_a_runtime_with_a_banner_naming_file_and_folder(tmp_path: Path) -> None:
    runtime = runtime_in(tmp_path / "cava-data")
    assert runtime.settings_problems == (f"shipping-settings.json não encontrado em {tmp_path / 'cava-data'}",)
    assert runtime.planning_enabled is True
    assert runtime.operator == "victor"
    assert runtime.data_directory == tmp_path / "cava-data"
    assert (tmp_path / "cava-data" / "cava.db").is_file()


def test_the_runtime_mediator_answers_without_starting_the_scheduler(tmp_path: Path) -> None:
    runtime = runtime_in(tmp_path)
    assert runtime.mediator.send(ListPlans()) == Ok(())
    assert runtime.scheduler is not None


def test_a_valid_shipping_file_leaves_no_problem(tmp_path: Path) -> None:
    (tmp_path / SHIPPING_FILE).write_text(json.dumps(VALID_SHIPPING), encoding="utf-8")
    runtime = runtime_in(tmp_path)
    assert runtime.settings_problems == ()
    assert runtime.planning_enabled is True


def test_a_malformed_shipping_file_disables_planning_and_shows_the_rejection(tmp_path: Path) -> None:
    (tmp_path / SHIPPING_FILE).write_text("{not json", encoding="utf-8")
    runtime = runtime_in(tmp_path)
    assert runtime.planning_enabled is False
    assert len(runtime.settings_problems) == 1
    assert "invalid JSON" in runtime.settings_problems[0]
    assert SHIPPING_FILE in runtime.settings_problems[0]


def test_a_malformed_monitoring_file_disables_planning(tmp_path: Path) -> None:
    (tmp_path / SHIPPING_FILE).write_text(json.dumps(VALID_SHIPPING), encoding="utf-8")
    (tmp_path / MONITORING_FILE).write_text("[", encoding="utf-8")
    runtime = runtime_in(tmp_path)
    assert runtime.planning_enabled is False
    assert any(MONITORING_FILE in problem for problem in runtime.settings_problems)


def test_a_malformed_alert_file_disables_planning(tmp_path: Path) -> None:
    (tmp_path / SHIPPING_FILE).write_text(json.dumps(VALID_SHIPPING), encoding="utf-8")
    (tmp_path / ALERT_FILE).write_text("[", encoding="utf-8")
    runtime = runtime_in(tmp_path)
    assert runtime.planning_enabled is False
    assert any(ALERT_FILE in problem for problem in runtime.settings_problems)


def test_a_file_that_is_not_utf8_is_malformed(tmp_path: Path) -> None:
    (tmp_path / MONITORING_FILE).write_bytes(b"\xff\xfe\x00bad")
    runtime = runtime_in(tmp_path)
    assert runtime.planning_enabled is False


def test_missing_monitoring_and_alert_files_use_the_defaults_silently(tmp_path: Path) -> None:
    (tmp_path / SHIPPING_FILE).write_text(json.dumps(VALID_SHIPPING), encoding="utf-8")
    runtime = runtime_in(tmp_path)
    assert runtime.settings_problems == ()
    assert runtime.planning_enabled is True


def test_a_malformed_file_and_a_missing_one_are_both_reported(tmp_path: Path) -> None:
    (tmp_path / ALERT_FILE).write_text("[", encoding="utf-8")
    runtime = runtime_in(tmp_path)
    assert len(runtime.settings_problems) == 2
    assert runtime.planning_enabled is False


def test_main_builds_the_runtime_and_runs_the_window_with_it(tmp_path: Path) -> None:
    paths = AppPaths(tmp_path)
    built: list[AppPaths] = []
    ran: list[DesktopRuntime] = []

    def builder(received: AppPaths) -> DesktopRuntime:
        built.append(received)
        return runtime_in(tmp_path)

    def run(runtime: DesktopRuntime) -> int:
        ran.append(runtime)
        return 3

    assert main(paths, builder, run) == 3
    assert built == [paths]
    assert len(ran) == 1


def test_main_resolves_the_paths_from_cava_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CAVA_HOME", str(tmp_path / "home"))
    received: list[AppPaths] = []

    def builder(paths: AppPaths) -> DesktopRuntime:
        received.append(paths)
        return runtime_in(tmp_path)

    main(None, builder, lambda runtime: 0)
    assert received == [AppPaths(tmp_path / "home")]


def test_main_exits_with_one_and_a_message_when_the_window_is_unavailable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def run(runtime: DesktopRuntime) -> int:
        raise DesktopUnavailable("the window is not available: nope")

    assert main(AppPaths(tmp_path), lambda paths: runtime_in(tmp_path), run) == 1
    captured = capsys.readouterr()
    assert "the window is not available" in captured.err
    assert "Traceback" not in captured.err


def test_python_dash_m_cava_app_exits_one_without_a_traceback_when_there_is_no_window(tmp_path: Path) -> None:
    if importlib.util.find_spec("cava.desktop.qt") is not None:
        pytest.skip("the window shell exists: starting the app would open a window")
    environment = {name: value for name, value in os.environ.items() if name in {"PATH", "SYSTEMROOT", "TEMP", "TMP"}}
    environment["CAVA_HOME"] = str(tmp_path / "data")
    environment["USERPROFILE"] = str(tmp_path)
    environment["HOME"] = str(tmp_path)
    result = subprocess.run(
        [sys.executable, "-m", "cava.app"], capture_output=True, text=True, env=environment, cwd=tmp_path, check=False
    )
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert "not available" in result.stderr


def test_there_is_no_command_line_in_cava() -> None:
    offenders = []
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if re.search(r"\bargparse\b|\bsys\.argv\b", text):
            offenders.append(path.relative_to(SRC).as_posix())
    assert offenders == []
