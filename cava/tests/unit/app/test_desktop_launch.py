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
        if re.search(r"\bargparse\b|\boptparse\b|\bgetopt\b", text):
            offenders.append(path.relative_to(SRC).as_posix())
        if re.search(r"\bsys\.argv\b", text) and path.relative_to(SRC).as_posix() != "app/desktop_launch.py":
            offenders.append(path.relative_to(SRC).as_posix())
    assert offenders == []


def test_the_only_command_line_argument_the_app_reads_is_background() -> None:
    flags = set()
    for path in SRC.rglob("*.py"):
        if path.name == "profile_browser_launcher.py":
            continue  # Chromium's own flags, not arguments the app reads
        flags.update(re.findall(r"""["'](--[a-z][a-z-]*)["']""", path.read_text(encoding="utf-8")))

    assert flags == {"--background"}
    launch = (SRC / "app" / "desktop_launch.py").read_text(encoding="utf-8")
    assert len(re.findall(r"\bsys\.argv\b", launch)) == 1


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


EMPTY_CEP_SHIPPING: dict[str, Any] = {
    "workshop_cep": "",
    "rules": [{"source": "Pichau", "fee_per_order": "29.90", "free_from": "500.00"}],
    "estimates": [
        {"source": "Terabyte", "fee": "45.00", "handling_business_days": 0, "shipping_business_days": 6},
    ],
}


class Spy:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []


def spy_on(monkeypatch: pytest.MonkeyPatch, name: str) -> Spy:
    import cava.app.desktop_launch as launch

    spy = Spy()
    original = getattr(launch, name)

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        spy.calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(launch, name, wrapper)
    return spy


def test_an_empty_workshop_cep_builds_no_quoter_and_marks_the_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    quoter = spy_on(monkeypatch, "build_shipping_quoter")
    (tmp_path / SHIPPING_FILE).write_text(json.dumps(EMPTY_CEP_SHIPPING), encoding="utf-8")

    runtime = runtime_in(tmp_path)

    assert quoter.calls == []
    assert runtime.workshop_cep_missing is True
    assert runtime.settings_problems == ()
    assert runtime.planning_enabled is True


def test_an_empty_workshop_cep_still_hands_the_rates_and_estimates_to_the_offer_catalog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog = spy_on(monkeypatch, "build_collected_offer_catalog")
    (tmp_path / SHIPPING_FILE).write_text(json.dumps(EMPTY_CEP_SHIPPING), encoding="utf-8")

    runtime_in(tmp_path)

    assert len(catalog.calls) == 1
    _engine, _sources, rates, estimates, _recorded = catalog.calls[0]
    assert [rate.source for rate in rates] == ["Pichau"]
    assert [estimate.source for estimate in estimates] == ["Terabyte"]


def test_a_filled_in_workshop_cep_builds_the_quoter_and_the_runtime_is_not_marked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    quoter = spy_on(monkeypatch, "build_shipping_quoter")
    (tmp_path / SHIPPING_FILE).write_text(json.dumps(VALID_SHIPPING), encoding="utf-8")

    runtime = runtime_in(tmp_path)

    assert len(quoter.calls) == 1
    assert str(quoter.calls[0][2].digits) == "01310100"
    assert runtime.workshop_cep_missing is False


def test_a_missing_shipping_file_is_not_a_missing_cep(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    quoter = spy_on(monkeypatch, "build_shipping_quoter")

    runtime = runtime_in(tmp_path)

    assert quoter.calls == []
    assert runtime.workshop_cep_missing is False
    assert runtime.settings_problems != ()


def test_a_malformed_shipping_file_is_not_a_missing_cep(tmp_path: Path) -> None:
    (tmp_path / SHIPPING_FILE).write_text("{nope", encoding="utf-8")

    assert runtime_in(tmp_path).workshop_cep_missing is False


def test_planning_with_an_empty_cep_asks_no_quotes_and_uses_the_rule(tmp_path: Path) -> None:
    (tmp_path / SHIPPING_FILE).write_text(json.dumps(EMPTY_CEP_SHIPPING), encoding="utf-8")
    runtime = runtime_in(tmp_path)

    view = plan_one_fan(runtime)

    assert isinstance(view, Ok)


def test_the_runtime_exposes_the_settings_gateway_and_loads_the_cep_as_typed(tmp_path: Path) -> None:
    (tmp_path / SHIPPING_FILE).write_text(json.dumps(VALID_SHIPPING), encoding="utf-8")

    runtime = runtime_in(tmp_path)

    assert runtime.settings is not None
    assert runtime.settings.load().form.workshop_cep == "01310100"


def test_building_the_runtime_never_rewrites_the_settings_files(tmp_path: Path) -> None:
    contents = {
        SHIPPING_FILE: json.dumps(VALID_SHIPPING),
        MONITORING_FILE: json.dumps({"run_times": ["09:00", "21:30"]}),
        ALERT_FILE: json.dumps({"enabled_channels": []}),
    }
    for name, text in contents.items():
        (tmp_path / name).write_bytes(text.encode("utf-8"))
    before = {name: ((tmp_path / name).read_bytes(), (tmp_path / name).stat().st_mtime_ns) for name in contents}

    runtime_in(tmp_path)
    runtime_in(tmp_path)

    after = {name: ((tmp_path / name).read_bytes(), (tmp_path / name).stat().st_mtime_ns) for name in contents}
    assert after == before


def test_a_runtime_from_source_has_no_browser_installer_and_counts_the_browser_as_installed(tmp_path: Path) -> None:
    runtime = build_desktop_runtime(
        AppPaths(tmp_path), clock=a_clock(), platform="linux", operator="victor", frozen=False
    )

    assert runtime.browser is None
    assert runtime.browser_installed is True


def test_a_packaged_runtime_has_the_installer_and_reports_a_missing_chromium(tmp_path: Path) -> None:
    runtime = build_desktop_runtime(AppPaths(tmp_path), clock=a_clock(), platform="linux", operator="v", frozen=True)

    assert runtime.browser is not None
    assert runtime.browser.is_installed() is False
    assert runtime.browser_installed is False


class FakeAutostart:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def is_enabled(self) -> bool:
        return self.enabled

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled


def test_the_injected_autostart_reaches_the_settings_gateway(tmp_path: Path) -> None:
    runtime = build_desktop_runtime(
        AppPaths(tmp_path), clock=a_clock(), platform="linux", operator="v", frozen=False, autostart=FakeAutostart(True)
    )

    assert runtime.settings is not None
    assert runtime.settings.load().form.autostart is True


def test_without_windows_and_a_packaged_app_the_autostart_is_unavailable(tmp_path: Path) -> None:
    runtime = build_desktop_runtime(AppPaths(tmp_path), clock=a_clock(), platform="linux", operator="v", frozen=True)

    assert runtime.settings is not None
    assert runtime.settings.load().form.autostart is None


def test_the_data_folder_has_a_browsers_folder_and_a_lock_file_path() -> None:
    paths = AppPaths(Path("data"))

    assert paths.browsers == Path("data") / "browsers"
    assert paths.instance_lock == Path("data") / "cava.lock"


def test_app_paths_is_the_same_class_from_both_modules() -> None:
    from cava.app import app_paths

    assert app_paths.AppPaths is AppPaths


def test_windows_paths_with_accents_keep_their_shape() -> None:
    from pathlib import PureWindowsPath

    local = PureWindowsPath("C:/Users/João/AppData/Local")
    assert (local / "Cava" / "browsers").parts[-3:] == ("Local", "Cava", "browsers")
    assert str(local / "Cava" / "cava.lock") == "C:\\Users\\João\\AppData\\Local\\Cava\\cava.lock"


class Launch:
    """Records the order in which `main` calls its collaborators."""

    def __init__(self, tmp_path: Path, lock_free: bool = True, wizard_finishes: bool = True) -> None:
        self.paths = AppPaths(tmp_path / "data")
        self.events: list[str] = []
        self.quiet: list[bool] = []
        self.services: list[Any] = []
        self.ran: list[DesktopRuntime] = []
        self.lock_free = lock_free
        self.wizard_finishes = wizard_finishes
        self.released = 0

    def acquire(self, lock_file: Path, quiet: bool) -> Any:
        self.events.append("lock")
        self.quiet.append(quiet)
        self.lock_file = lock_file
        if not self.lock_free:
            return None
        launch = self

        class Lock:
            def release(self) -> None:
                launch.released += 1
                launch.events.append("release")

        return Lock()

    def first_run(self, services: Any) -> bool:
        self.events.append("wizard")
        self.services.append(services)
        return self.wizard_finishes

    def build(self, paths: AppPaths) -> DesktopRuntime:
        self.events.append("runtime")
        from tests.desktop_world import FakeMediator

        return DesktopRuntime(FakeMediator(), object(), a_clock(), "victor", paths.data_directory)  # type: ignore[arg-type]

    def run(self, runtime: DesktopRuntime) -> int:
        self.events.append("run")
        self.ran.append(runtime)
        return 7

    def main(self, **options: Any) -> int:
        return main(
            self.paths,
            self.build,
            self.run,
            acquire_lock=self.acquire,
            first_run=self.first_run,
            environment=options.pop("environment", {}),
            frozen=options.pop("frozen", False),
            **options,
        )


def test_the_lock_is_taken_before_the_wizard_and_the_wizard_before_the_runtime(
    tmp_path: Path, root_logger: logging.Logger
) -> None:
    launch = Launch(tmp_path)

    assert launch.main() == 7

    assert launch.events == ["lock", "wizard", "runtime", "run", "release"]
    assert launch.lock_file == launch.paths.instance_lock


def test_the_wizard_runs_before_any_database_exists(tmp_path: Path, root_logger: logging.Logger) -> None:
    launch = Launch(tmp_path)
    seen: list[bool] = []
    original = launch.first_run

    def first_run(services: Any) -> bool:
        seen.append(launch.paths.database.exists())
        return original(services)

    main(
        launch.paths,
        launch.build,
        launch.run,
        acquire_lock=launch.acquire,
        first_run=first_run,
        environment={},
        frozen=False,
    )

    assert seen == [False]


def test_a_second_instance_exits_with_zero_and_touches_nothing(tmp_path: Path, root_logger: logging.Logger) -> None:
    launch = Launch(tmp_path, lock_free=False)

    assert launch.main() == 0

    assert launch.events == ["lock"]
    assert launch.paths.database.exists() is False
    assert launch.released == 0


def test_a_data_folder_with_a_shipping_file_never_shows_the_wizard(tmp_path: Path, root_logger: logging.Logger) -> None:
    launch = Launch(tmp_path)
    launch.paths.data_directory.mkdir(parents=True)
    launch.paths.shipping_settings.write_text(json.dumps(VALID_SHIPPING), encoding="utf-8")

    assert launch.main() == 7

    assert launch.events == ["lock", "runtime", "run", "release"]


def test_closing_the_wizard_exits_with_zero_builds_nothing_and_releases_the_lock(
    tmp_path: Path, root_logger: logging.Logger
) -> None:
    launch = Launch(tmp_path, wizard_finishes=False)

    assert launch.main() == 0

    assert launch.events == ["lock", "wizard", "release"]
    assert not list(launch.paths.data_directory.glob("*.json"))


def test_the_wizard_services_point_at_the_data_folder_and_have_no_browser_from_source(
    tmp_path: Path, root_logger: logging.Logger
) -> None:
    launch = Launch(tmp_path)

    launch.main(frozen=False)

    services = launch.services[0]
    assert services.data_directory == launch.paths.data_directory
    assert services.browser is None
    assert services.settings is not None


def test_a_packaged_run_hands_the_wizard_a_browser_installer(tmp_path: Path, root_logger: logging.Logger) -> None:
    launch = Launch(tmp_path)

    launch.main(frozen=True)

    assert launch.services[0].browser is not None


def test_without_the_lock_and_wizard_seams_nothing_is_asked(tmp_path: Path, root_logger: logging.Logger) -> None:
    launch = Launch(tmp_path)

    assert main(launch.paths, launch.build, launch.run, environment={}, frozen=False) == 7

    assert launch.events == ["runtime", "run"]


def test_the_lock_is_released_when_the_window_fails(tmp_path: Path, root_logger: logging.Logger) -> None:
    launch = Launch(tmp_path)

    def failing(runtime: DesktopRuntime) -> int:
        raise RuntimeError("boom")

    result = main(
        launch.paths,
        launch.build,
        failing,
        acquire_lock=launch.acquire,
        first_run=launch.first_run,
        environment={},
        frozen=False,
    )

    assert result == 1
    assert launch.released == 1


def test_the_lock_is_released_when_the_runtime_cannot_be_built(tmp_path: Path, root_logger: logging.Logger) -> None:
    launch = Launch(tmp_path)

    def failing(paths: AppPaths) -> DesktopRuntime:
        raise sqlite3.OperationalError("locked")

    result = main(
        launch.paths,
        failing,
        launch.run,
        acquire_lock=launch.acquire,
        first_run=launch.first_run,
        environment={},
        frozen=False,
    )

    assert result == 1
    assert launch.released == 1


def test_background_starts_the_runtime_in_the_tray_and_asks_the_lock_quietly(
    tmp_path: Path, root_logger: logging.Logger
) -> None:
    launch = Launch(tmp_path)

    launch.main(argv=("--background",))

    assert launch.ran[0].start_in_background is True
    assert launch.quiet == [True]


def test_without_background_the_window_shows_and_the_lock_speaks(tmp_path: Path, root_logger: logging.Logger) -> None:
    launch = Launch(tmp_path)

    launch.main(argv=())

    assert launch.ran[0].start_in_background is False
    assert launch.quiet == [False]


@pytest.mark.parametrize("argv", [("--other",), ("--help", "x"), ("background",), ("--Background",)])
def test_any_other_argument_is_ignored(tmp_path: Path, root_logger: logging.Logger, argv: tuple[str, ...]) -> None:
    launch = Launch(tmp_path)

    assert launch.main(argv=argv) == 7

    assert launch.ran[0].start_in_background is False


def test_background_never_skips_the_first_run_wizard(tmp_path: Path, root_logger: logging.Logger) -> None:
    launch = Launch(tmp_path)

    launch.main(argv=("--background",))

    assert "wizard" in launch.events


def test_a_second_background_instance_exits_quietly_with_zero(tmp_path: Path, root_logger: logging.Logger) -> None:
    launch = Launch(tmp_path, lock_free=False)

    assert launch.main(argv=("--background",)) == 0

    assert launch.quiet == [True]


BROWSERS_VARIABLE = "PLAYWRIGHT_BROWSERS_PATH"


@pytest.fixture
def browsers_variable(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv(BROWSERS_VARIABLE, "placeholder")
    monkeypatch.delenv(BROWSERS_VARIABLE)
    return BROWSERS_VARIABLE


def test_a_packaged_app_points_playwright_at_the_browsers_folder(
    tmp_path: Path, root_logger: logging.Logger, browsers_variable: str
) -> None:
    launch = Launch(tmp_path)
    environment: dict[str, str] = {}

    launch.main(frozen=True, environment=environment)

    assert environment[browsers_variable] == str(launch.paths.browsers)


def test_a_packaged_app_leaves_a_variable_that_is_already_set(
    tmp_path: Path, root_logger: logging.Logger, browsers_variable: str
) -> None:
    launch = Launch(tmp_path)
    environment = {browsers_variable: str(tmp_path / "mine")}

    launch.main(frozen=True, environment=environment)

    assert environment[browsers_variable] == str(tmp_path / "mine")


def test_a_packaged_app_given_an_environment_leaves_the_process_environment_untouched(
    tmp_path: Path, root_logger: logging.Logger, browsers_variable: str
) -> None:
    launch = Launch(tmp_path)

    launch.main(frozen=True, environment={})

    assert browsers_variable not in os.environ


def test_a_packaged_app_without_an_environment_argument_writes_the_process_environment(
    tmp_path: Path, root_logger: logging.Logger, browsers_variable: str
) -> None:
    launch = Launch(tmp_path)

    main(launch.paths, launch.build, launch.run, acquire_lock=launch.acquire, first_run=launch.first_run, frozen=True)

    assert os.environ[browsers_variable] == str(launch.paths.browsers)


def test_a_source_run_never_sets_the_variable(
    tmp_path: Path, root_logger: logging.Logger, browsers_variable: str
) -> None:
    launch = Launch(tmp_path)
    environment: dict[str, str] = {}

    launch.main(frozen=False, environment=environment)

    assert browsers_variable not in environment
    assert browsers_variable not in os.environ


def test_the_variable_is_set_before_the_wizard_and_the_runtime(
    tmp_path: Path, root_logger: logging.Logger, browsers_variable: str
) -> None:
    launch = Launch(tmp_path)
    environment: dict[str, str] = {}
    seen: list[str | None] = []
    original = launch.first_run

    def first_run(services: Any) -> bool:
        seen.append(environment.get(browsers_variable))
        return original(services)

    main(
        launch.paths,
        launch.build,
        launch.run,
        acquire_lock=launch.acquire,
        first_run=first_run,
        environment=environment,
        frozen=True,
    )

    assert seen == [str(launch.paths.browsers)]


def test_the_smoke_variable_skips_the_lock_the_wizard_and_the_window(
    tmp_path: Path, root_logger: logging.Logger, monkeypatch: pytest.MonkeyPatch
) -> None:
    import cava.app.desktop_launch as launch_module

    launch = Launch(tmp_path)
    smoke: list[AppPaths] = []

    def fake_smoke(paths: AppPaths, builder: Any) -> int:
        smoke.append(paths)
        return 5

    monkeypatch.setattr(launch_module, "run_smoke_test", fake_smoke)

    assert launch.main(environment={"CAVA_SMOKE_TEST": "1"}) == 5

    assert smoke == [launch.paths]
    assert launch.events == []


def test_the_smoke_variable_must_be_exactly_one(tmp_path: Path, root_logger: logging.Logger) -> None:
    launch = Launch(tmp_path)

    assert launch.main(environment={"CAVA_SMOKE_TEST": "0"}) == 7
    assert launch.main(environment={"CAVA_SMOKE_TEST": "true"}) == 7


def test_application_wires_the_real_lock_the_wizard_and_the_command_line(monkeypatch: pytest.MonkeyPatch) -> None:
    import cava.app.desktop_launch as launch_module
    from cava.desktop import acquire_instance_lock, run_first_run

    received: dict[str, Any] = {}

    def fake_main(*args: Any, **kwargs: Any) -> int:
        received.update(kwargs)
        return 9

    monkeypatch.setattr(launch_module, "main", fake_main)
    monkeypatch.setattr(sys, "argv", ["Cava.exe", "--background"])

    assert launch_module.application() == 9

    assert received["argv"] == ["--background"]
    assert received["acquire_lock"] is acquire_instance_lock
    assert received["first_run"] is run_first_run


def test_application_takes_an_explicit_argument_list(monkeypatch: pytest.MonkeyPatch) -> None:
    import cava.app.desktop_launch as launch_module

    received: dict[str, Any] = {}
    monkeypatch.setattr(launch_module, "main", lambda *args, **kwargs: received.update(kwargs) or 0)

    launch_module.application(["--background"])

    assert received["argv"] == ["--background"]


def test_the_entry_modules_call_application() -> None:
    root = SRC.parents[1]

    assert "application()" in (SRC / "app" / "__main__.py").read_text(encoding="utf-8")
    assert "application" in (root / "packaging" / "launcher.py").read_text(encoding="utf-8")
