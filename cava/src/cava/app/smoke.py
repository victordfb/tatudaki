import logging
import os
from collections.abc import Callable, Mapping
from pathlib import Path

from cava.app.app_paths import AppPaths
from cava.app.database import MIGRATION_VERSION_LOCATIONS, applied_heads, create_database_engine, migration_heads
from cava.desktop import check_shell
from cava.desktop.runtime import DesktopRuntime

SMOKE_VARIABLE = "CAVA_SMOKE_TEST"
RESULT_FILE = "smoke-result.txt"
OK = "OK"

_logger = logging.getLogger(__name__)


def is_smoke_test(environment: Mapping[str, str]) -> bool:
    return environment.get(SMOKE_VARIABLE) == "1"


def run_smoke_test(
    paths: AppPaths,
    runtime_builder: Callable[[AppPaths], DesktopRuntime],
    shell_check: Callable[[DesktopRuntime], None] = check_shell,
) -> int:
    """The packaged-app check of CI: runs the migrations, builds the shell offscreen and writes `smoke-result.txt`.

    It starts no scheduler and no event loop, and it never shows the wizard or the single-instance dialog.
    """
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        runtime = runtime_builder(paths)
        _check_every_branch(paths.database)
        shell_check(runtime)
    except Exception as failure:
        _logger.exception("The smoke test failed")
        _write_result(paths, f"{type(failure).__name__}: {failure}")
        return 1
    _write_result(paths, OK)
    return 0


def _check_every_branch(database: Path) -> None:
    expected = migration_heads()
    if len(expected) < len(MIGRATION_VERSION_LOCATIONS):
        raise RuntimeError(
            f"found {len(expected)} migration heads, fewer than the {len(MIGRATION_VERSION_LOCATIONS)} folders"
        )
    engine = create_database_engine(database)
    try:
        applied = applied_heads(engine)
    finally:
        engine.dispose()
    if applied != expected:
        raise RuntimeError(f"migrations applied {sorted(applied)}, expected {sorted(expected)}")


def _write_result(paths: AppPaths, text: str) -> None:
    paths.data_directory.mkdir(parents=True, exist_ok=True)
    (paths.data_directory / RESULT_FILE).write_text(text, encoding="utf-8")
