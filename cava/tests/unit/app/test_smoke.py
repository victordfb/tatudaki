import logging
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from cava.app.app_paths import AppPaths
from cava.app.database import MIGRATION_VERSION_LOCATIONS, migration_heads
from cava.app.desktop_launch import build_desktop_runtime, main
from cava.app.smoke import RESULT_FILE, SMOKE_VARIABLE, is_smoke_test, run_smoke_test
from cava.desktop.runtime import DesktopRuntime
from tests.desktop_world import a_clock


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


@pytest.fixture(autouse=True)
def offscreen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")


def real_runtime(paths: AppPaths) -> DesktopRuntime:
    return build_desktop_runtime(paths, clock=a_clock(), platform="linux", operator="victor", frozen=False)


def test_only_the_exact_value_one_is_a_smoke_test() -> None:
    assert is_smoke_test({SMOKE_VARIABLE: "1"}) is True
    assert is_smoke_test({SMOKE_VARIABLE: "0"}) is False
    assert is_smoke_test({SMOKE_VARIABLE: ""}) is False
    assert is_smoke_test({SMOKE_VARIABLE: "true"}) is False
    assert is_smoke_test({}) is False


def test_a_good_smoke_test_returns_zero_and_writes_ok_without_a_trailing_newline(tmp_path: Path) -> None:
    paths = AppPaths(tmp_path / "home")
    checked: list[DesktopRuntime] = []

    assert run_smoke_test(paths, real_runtime, checked.append) == 0

    assert (paths.data_directory / RESULT_FILE).read_bytes() == b"OK"
    assert len(checked) == 1


def test_the_smoke_test_applies_every_migration_branch(tmp_path: Path) -> None:
    paths = AppPaths(tmp_path)

    run_smoke_test(paths, real_runtime, lambda runtime: None)

    from cava.app.database import applied_heads, create_database_engine

    engine = create_database_engine(paths.database)
    try:
        assert applied_heads(engine) == migration_heads()
    finally:
        engine.dispose()
    assert len(migration_heads()) >= len(MIGRATION_VERSION_LOCATIONS)


def test_the_discounts_folder_holds_two_branches_so_there_is_one_head_more_than_folders() -> None:
    assert len(migration_heads()) == len(MIGRATION_VERSION_LOCATIONS) + 1


def test_a_runtime_builder_that_raises_writes_the_exception_and_returns_one(
    tmp_path: Path, root_logger: logging.Logger
) -> None:
    paths = AppPaths(tmp_path)

    def failing(received: AppPaths) -> DesktopRuntime:
        raise RuntimeError("cannot build")

    assert run_smoke_test(paths, failing, lambda runtime: None) == 1

    assert (tmp_path / RESULT_FILE).read_text(encoding="utf-8") == "RuntimeError: cannot build"


def test_a_shell_that_cannot_be_built_is_a_failure(tmp_path: Path, root_logger: logging.Logger) -> None:
    def broken(runtime: DesktopRuntime) -> None:
        raise ImportError("qwindows plugin missing")

    assert run_smoke_test(AppPaths(tmp_path), real_runtime, broken) == 1

    assert "ImportError: qwindows plugin missing" in (tmp_path / RESULT_FILE).read_text(encoding="utf-8")


def test_a_database_missing_a_branch_fails_the_check(tmp_path: Path, root_logger: logging.Logger) -> None:
    def stale(paths: AppPaths) -> DesktopRuntime:
        runtime = real_runtime(paths)
        import sqlite3

        with sqlite3.connect(paths.database) as connection:
            connection.execute("DELETE FROM alembic_version WHERE version_num = 'alerts_0001'")
        return runtime

    assert run_smoke_test(AppPaths(tmp_path), stale, lambda runtime: None) == 1

    assert "migrations applied" in (tmp_path / RESULT_FILE).read_text(encoding="utf-8")


def test_the_result_file_is_written_even_when_the_data_folder_does_not_exist_yet(tmp_path: Path) -> None:
    paths = AppPaths(tmp_path / "not" / "yet")

    run_smoke_test(paths, real_runtime, lambda runtime: None)

    assert (paths.data_directory / RESULT_FILE).exists()


def test_the_smoke_test_starts_no_scheduler(tmp_path: Path) -> None:
    started: list[bool] = []

    class Scheduler:
        def start(self) -> None:
            started.append(True)

        def stop(self) -> None:
            started.append(False)

    def builder(paths: AppPaths) -> DesktopRuntime:
        import dataclasses

        return dataclasses.replace(real_runtime(paths), scheduler=Scheduler())

    assert run_smoke_test(AppPaths(tmp_path), builder, lambda runtime: None) == 0

    assert started == []


def test_main_in_smoke_mode_on_a_temporary_home_returns_zero_and_ok(
    tmp_path: Path, root_logger: logging.Logger
) -> None:
    paths = AppPaths(tmp_path / "home")
    seen: list[str] = []

    def run(runtime: DesktopRuntime) -> int:
        seen.append("window")
        return 0

    result = main(paths, real_runtime, run, environment={SMOKE_VARIABLE: "1"}, frozen=False)

    assert result == 0
    assert (paths.data_directory / RESULT_FILE).read_text(encoding="utf-8") == "OK"
    assert seen == []
    assert not paths.shipping_settings.exists()


def test_main_in_smoke_mode_returns_one_when_the_runtime_builder_raises(
    tmp_path: Path, root_logger: logging.Logger
) -> None:
    paths = AppPaths(tmp_path)

    def failing(received: AppPaths) -> DesktopRuntime:
        raise RuntimeError("no migrations on disk")

    assert main(paths, failing, lambda runtime: 0, environment={SMOKE_VARIABLE: "1"}, frozen=False) == 1

    assert (tmp_path / RESULT_FILE).read_text(encoding="utf-8") == "RuntimeError: no migrations on disk"


def test_without_the_variable_main_runs_the_window_and_writes_no_result(
    tmp_path: Path, root_logger: logging.Logger
) -> None:
    paths = AppPaths(tmp_path)

    assert main(paths, real_runtime, lambda runtime: 4, environment={}, frozen=False) == 4

    assert not (tmp_path / RESULT_FILE).exists()


def test_main_in_smoke_mode_defaults_the_qt_platform_to_offscreen(
    tmp_path: Path, root_logger: logging.Logger, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("QT_QPA_PLATFORM")

    run_smoke_test(AppPaths(tmp_path), real_runtime, lambda runtime: None)

    assert os.environ["QT_QPA_PLATFORM"] == "offscreen"
