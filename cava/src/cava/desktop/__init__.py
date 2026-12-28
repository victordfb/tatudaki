import importlib
from pathlib import Path
from types import ModuleType

from cava.desktop.first_run_view_model import FirstRunServices
from cava.desktop.instance_port import InstanceLock
from cava.desktop.runtime import DesktopRuntime

__all__ = [
    "DesktopRuntime",
    "DesktopUnavailable",
    "FirstRunServices",
    "acquire_instance_lock",
    "check_shell",
    "main",
    "run_first_run",
]


class DesktopUnavailable(Exception):  # noqa: N818 - says why the window cannot open
    pass


def _qt_module(name: str) -> ModuleType:
    """The Qt modules are loaded here so importing the package needs no PySide6."""
    try:
        return importlib.import_module(f"cava.desktop.qt.{name}")
    except ModuleNotFoundError as missing:
        if (missing.name or "").split(".")[0] not in {"PySide6", "shiboken6"} and not (missing.name or "").startswith(
            "cava.desktop.qt"
        ):
            raise
        raise DesktopUnavailable(f"the window is not available: {missing}") from missing


def main(runtime: DesktopRuntime) -> int:
    """Opens the window (hidden in the tray when the runtime starts in the background) and runs until "Sair"."""
    exit_code: int = _qt_module("app_shell").run(runtime)
    return exit_code


def run_first_run(services: FirstRunServices) -> bool:
    """Shows the first-run wizard; True when it was finished, False when it was closed before the end."""
    finished: bool = _qt_module("first_run_dialog").run(services)
    return finished


def acquire_instance_lock(lock_file: Path, quiet: bool) -> InstanceLock | None:
    """The single-instance lock, or None (after telling the person, unless `quiet`) when Cava already runs."""
    lock: InstanceLock | None = _qt_module("single_instance").acquire(lock_file, quiet)
    return lock


def check_shell(runtime: DesktopRuntime) -> None:
    """The smoke test: builds the shell offscreen, without a tray, and does not run it."""
    _qt_module("app_shell").check(runtime)
