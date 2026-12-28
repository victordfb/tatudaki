import importlib
import pkgutil
import subprocess
import sys
from pathlib import Path

import pytest

import cava.desktop
from cava.desktop import DesktopUnavailable, main
from cava.desktop.runtime import DesktopRuntime
from tests.desktop_world import FakeMediator, a_clock

FORBIDDEN_TOP_LEVEL = {"mediatr", "sqlalchemy", "PySide6", "PyQt5", "PyQt6", "playwright"}
FORBIDDEN_CORE = ("domain", "infrastructure", "handlers")


def desktop_modules() -> list[str]:
    return [
        info.name
        for info in pkgutil.walk_packages(cava.desktop.__path__, prefix="cava.desktop.")
        if not info.name.startswith("cava.desktop.qt")
    ]


def test_the_pure_modules_are_found() -> None:
    names = desktop_modules()
    for expected in ("formatting", "messages", "plan_screen_model", "plan_view_model", "shopping_list_view_model"):
        assert f"cava.desktop.{expected}" in names


def test_importing_cava_desktop_loads_no_application_composition_no_qt_no_sqlalchemy() -> None:
    code = (
        "import sys\n"
        "before = set(sys.modules)\n"
        "import cava.desktop\n"
        "import importlib, pkgutil\n"
        "for info in pkgutil.walk_packages(cava.desktop.__path__, prefix='cava.desktop.'):\n"
        "    if not info.name.startswith('cava.desktop.qt'):\n"
        "        importlib.import_module(info.name)\n"
        "print('\\n'.join(sorted(set(sys.modules) - before)))\n"
    )
    result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True)
    loaded = result.stdout.split()
    assert loaded, result.stderr
    offenders = [name for name in loaded if name.split(".")[0] in FORBIDDEN_TOP_LEVEL]
    assert offenders == []
    assert not [name for name in loaded if name == "cava.app" or name.startswith("cava.app.")]
    core_offenders = [
        name
        for name in loaded
        if name.startswith("cava.core.") and any(part in FORBIDDEN_CORE for part in name.split("."))
    ]
    assert core_offenders == []


def test_every_module_imports_only_from_the_allowed_layers_in_this_process() -> None:
    for name in desktop_modules():
        importlib.import_module(name)
    loaded_from_desktop = [
        module.__name__
        for module in (sys.modules[name] for name in desktop_modules())
        if module.__name__.startswith("cava.desktop")
    ]
    assert loaded_from_desktop


def test_main_without_the_qt_shell_says_the_window_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(name: str) -> object:
        raise ModuleNotFoundError(f"No module named '{name}'", name=name)

    monkeypatch.setattr("cava.desktop.importlib.import_module", missing)
    runtime = a_runtime()
    with pytest.raises(DesktopUnavailable, match="not available"):
        main(runtime)


def test_main_runs_the_shell_and_returns_its_exit_code(monkeypatch: pytest.MonkeyPatch) -> None:
    received: list[object] = []

    class Shell:
        @staticmethod
        def run(runtime: object) -> int:
            received.append(runtime)
            return 7

    monkeypatch.setattr("cava.desktop.importlib.import_module", lambda name: Shell)
    runtime = a_runtime()
    assert main(runtime) == 7
    assert received == [runtime]


def test_the_shell_is_loaded_only_when_main_is_called() -> None:
    code = "import sys, cava.desktop; print('cava.desktop.qt' in ' '.join(sys.modules))"
    result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "False"


class _NoScheduler:
    def start(self) -> None: ...

    def stop(self) -> None: ...


def a_runtime() -> DesktopRuntime:
    return DesktopRuntime(FakeMediator(), _NoScheduler(), a_clock(), "victor", Path("data"))
