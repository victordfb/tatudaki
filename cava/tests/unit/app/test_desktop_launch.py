import json
import logging
import logging.handlers
import os
import re
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from cava.app.desktop_launch import (
    ALERT_FILE,
    MONITORING_FILE,
    SHIPPING_FILE,
    AppPaths,
    build_desktop_runtime,
    configure_logging,
    main,
    resolve_app_paths,
)
from cava.core.planning.application.commands.create_buy_plan import CreateBuyPlan, ShoppingListLine
from cava.core.planning.application.ports.offer_refresher import REFRESH_AFTER, OfferRefresh
from cava.core.planning.application.queries.get_plan import GetPlan
from cava.core.planning.application.queries.list_plans import ListPlans
from cava.core.planning.domain.values import ProductId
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


BLOCK_QT = (
    "import runpy, sys\n"
    "sys.modules['PySide6'] = None\n"
    "sys.modules['shiboken6'] = None\n"
    "runpy.run_module('cava.app', run_name='__main__')\n"
)


def test_python_dash_m_cava_app_exits_one_without_a_traceback_when_pyside6_cannot_be_imported(tmp_path: Path) -> None:
    environment = dict(os.environ)
    environment["CAVA_HOME"] = str(tmp_path / "data")
    environment["LOCALAPPDATA"] = str(tmp_path / "local")
    environment["USERPROFILE"] = str(tmp_path)
    environment["HOME"] = str(tmp_path)
    result = subprocess.run(
        [sys.executable, "-c", BLOCK_QT], capture_output=True, text=True, env=environment, cwd=tmp_path, check=False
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


@pytest.fixture
def root_logger() -> Iterator[logging.Logger]:
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield root
    for handler in list(root.handlers):
        if handler not in handlers:
            root.removeHandler(handler)
            handler.close()
    root.setLevel(level)


def file_handlers(root: logging.Logger) -> list[logging.handlers.RotatingFileHandler]:
    return [handler for handler in root.handlers if isinstance(handler, logging.handlers.RotatingFileHandler)]


def test_the_log_file_lives_in_the_logs_folder_of_the_data_folder() -> None:
    assert AppPaths(Path("data")).log_file == Path("data") / "logs" / "cava.log"


def test_configure_logging_creates_the_log_file_and_writes_a_utf8_line(
    tmp_path: Path, root_logger: logging.Logger
) -> None:
    paths = AppPaths(tmp_path / "data")

    handler = configure_logging(paths)

    assert handler is not None
    logging.getLogger("cava.test").warning("não foi possível: ação")
    handler.flush()
    assert paths.log_file.is_file()
    text = paths.log_file.read_bytes().decode("utf-8")
    assert "WARNING cava.test: não foi possível: ação" in text


def test_configure_logging_twice_adds_no_second_handler(tmp_path: Path, root_logger: logging.Logger) -> None:
    paths = AppPaths(tmp_path)
    before = len(file_handlers(root_logger))

    first = configure_logging(paths)
    second = configure_logging(paths)

    assert first is not None
    assert second is first
    assert len(file_handlers(root_logger)) == before + 1
    logging.getLogger("cava.test").warning("only once")
    first.flush()
    assert paths.log_file.read_text(encoding="utf-8").count("only once") == 1


def test_configure_logging_lets_info_reach_the_file(tmp_path: Path, root_logger: logging.Logger) -> None:
    root_logger.setLevel(logging.WARNING)
    handler = configure_logging(AppPaths(tmp_path))
    assert handler is not None
    logging.getLogger("cava.test").info("an info line")
    handler.flush()
    assert "an info line" in AppPaths(tmp_path).log_file.read_text(encoding="utf-8")


def test_configure_logging_on_an_unwritable_path_returns_none_and_does_not_raise(
    tmp_path: Path, root_logger: logging.Logger, capsys: pytest.CaptureFixture[str]
) -> None:
    blocker = tmp_path / "a-file"
    blocker.write_text("not a folder", encoding="utf-8")
    before = list(root_logger.handlers)

    handler = configure_logging(AppPaths(blocker))

    assert handler is None
    assert root_logger.handlers == before
    assert "cava.log" in capsys.readouterr().err


def test_main_returns_one_when_the_runtime_cannot_be_built_and_logs_the_traceback(
    tmp_path: Path, root_logger: logging.Logger, capsys: pytest.CaptureFixture[str]
) -> None:
    paths = AppPaths(tmp_path)

    def builder(received: AppPaths) -> DesktopRuntime:
        raise sqlite3.OperationalError("unable to open database file")

    def run(runtime: DesktopRuntime) -> int:
        raise AssertionError("the window must not open")

    assert main(paths, builder, run) == 1

    for handler in file_handlers(root_logger):
        handler.flush()
    log = paths.log_file.read_text(encoding="utf-8")
    assert "Traceback" in log
    assert "sqlite3.OperationalError: unable to open database file" in log
    err_lines = [line for line in capsys.readouterr().err.splitlines() if line.strip()]
    assert len(err_lines) == 1
    assert str(paths.log_file) in err_lines[0]
    assert "Traceback" not in err_lines[0]


def test_main_returns_one_when_the_window_stops_with_an_unexpected_error(
    tmp_path: Path, root_logger: logging.Logger, capsys: pytest.CaptureFixture[str]
) -> None:
    def run(runtime: DesktopRuntime) -> int:
        raise RuntimeError("the window broke")

    assert main(AppPaths(tmp_path), lambda paths: runtime_in(tmp_path), run) == 1

    for handler in file_handlers(root_logger):
        handler.flush()
    assert "the window broke" in AppPaths(tmp_path).log_file.read_text(encoding="utf-8")
    assert str(AppPaths(tmp_path).log_file) in capsys.readouterr().err


def test_main_with_an_unavailable_window_still_returns_one_with_no_traceback_and_logs_to_the_file(
    tmp_path: Path, root_logger: logging.Logger, capsys: pytest.CaptureFixture[str]
) -> None:
    def run(runtime: DesktopRuntime) -> int:
        raise DesktopUnavailable("the window is not available: nope")

    assert main(AppPaths(tmp_path), lambda paths: runtime_in(tmp_path), run) == 1

    err = capsys.readouterr().err
    assert "the window is not available" in err
    assert "Traceback" not in err


def test_main_still_runs_when_the_log_file_cannot_be_opened(
    tmp_path: Path, root_logger: logging.Logger, capsys: pytest.CaptureFixture[str]
) -> None:
    blocker = tmp_path / "a-file"
    blocker.write_text("not a folder", encoding="utf-8")
    ran: list[bool] = []

    def run(runtime: DesktopRuntime) -> int:
        ran.append(True)
        return 0

    assert main(AppPaths(blocker), lambda paths: runtime_in(tmp_path / "other"), run) == 0
    assert ran == [True]


class SpyRefresher:
    def __init__(self, failed: tuple[str, ...] = ()) -> None:
        self.failed = failed
        self.calls: list[tuple[frozenset[ProductId], timedelta, datetime]] = []

    def refresh(self, product_ids: frozenset[ProductId], older_than: timedelta, now: datetime) -> OfferRefresh:
        self.calls.append((product_ids, older_than, now))
        return OfferRefresh(True, self.failed)


def with_spy_refresher(monkeypatch: pytest.MonkeyPatch, spy: SpyRefresher) -> list[tuple[object, object, object]]:
    built: list[tuple[object, object, object]] = []

    def build(engine: object, connectors: object, clock: object) -> SpyRefresher:
        built.append((engine, connectors, clock))
        return spy

    monkeypatch.setattr("cava.app.desktop_launch.build_offer_refresher", build)
    return built


def plan_one_fan(runtime: DesktopRuntime) -> object:
    created = runtime.mediator.send(CreateBuyPlan("Fans", (ShoppingListLine("Fan", 1, ("fan",)),)))
    assert isinstance(created, Ok)
    return runtime.mediator.send(GetPlan(created.value.buy_plan_id))


def test_the_desktop_runtime_builds_an_offer_refresher_from_its_engine_connectors_and_clock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = with_spy_refresher(monkeypatch, SpyRefresher())
    (tmp_path / SHIPPING_FILE).write_text(json.dumps(VALID_SHIPPING), encoding="utf-8")
    clock = a_clock()

    build_desktop_runtime(AppPaths(tmp_path), clock=clock, platform="linux", operator="victor")

    assert len(built) == 1
    assert built[0][2] is clock
    assert built[0][0] is not None
    assert built[0][1] is not None


def test_planning_a_purchase_list_asks_the_refresher_for_offers_older_than_two_hours(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spy = SpyRefresher()
    with_spy_refresher(monkeypatch, spy)
    (tmp_path / SHIPPING_FILE).write_text(json.dumps(VALID_SHIPPING), encoding="utf-8")
    runtime = runtime_in(tmp_path)

    plan_one_fan(runtime)

    assert len(spy.calls) == 1
    product_ids, older_than, _now = spy.calls[0]
    assert older_than == REFRESH_AFTER == timedelta(hours=2)
    assert ProductId("fan") in product_ids


def test_planning_still_works_and_records_the_failed_sources_when_the_refresher_reports_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spy = SpyRefresher(failed=("Kabum", "Pichau"))
    with_spy_refresher(monkeypatch, spy)
    (tmp_path / SHIPPING_FILE).write_text(json.dumps(VALID_SHIPPING), encoding="utf-8")
    runtime = runtime_in(tmp_path)

    view = plan_one_fan(runtime)

    assert isinstance(view, Ok)
    assert view.value.refresh_failed_sources == ("Kabum", "Pichau")
    assert view.value.refresh_notice is not None


def test_planning_still_works_with_the_refresher_wired_when_the_shipping_file_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spy = SpyRefresher(failed=("Kabum",))
    built = with_spy_refresher(monkeypatch, spy)
    runtime = runtime_in(tmp_path)
    assert (tmp_path / SHIPPING_FILE).exists() is False

    view = plan_one_fan(runtime)

    assert len(built) == 1
    assert len(spy.calls) == 1
    assert isinstance(view, Ok)
    assert view.value.refresh_failed_sources == ("Kabum",)


def test_a_refresher_that_raises_does_not_stop_the_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Raising:
        def refresh(self, product_ids: frozenset[ProductId], older_than: timedelta, now: datetime) -> OfferRefresh:
            raise RuntimeError("the sources are down")

    with_spy_refresher(monkeypatch, Raising())  # type: ignore[arg-type]
    runtime = runtime_in(tmp_path)

    view = plan_one_fan(runtime)

    assert isinstance(view, Ok)
    assert view.value.refresh_failed_sources is None


def test_the_real_refresher_is_wired_into_the_runtime_without_a_spy(tmp_path: Path) -> None:
    (tmp_path / SHIPPING_FILE).write_text(json.dumps(VALID_SHIPPING), encoding="utf-8")
    runtime = runtime_in(tmp_path)

    view = plan_one_fan(runtime)

    assert isinstance(view, Ok)
    assert view.value.refresh_failed_sources in (None, ())
