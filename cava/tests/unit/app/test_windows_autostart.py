from pathlib import Path, PureWindowsPath

from cava.app.windows_autostart import (
    RUN_KEY,
    VALUE_NAME,
    WindowsRunKeyAutostart,
    create_autostart,
    startup_command,
)

EXECUTABLE = r"C:\Users\João\AppData\Local\Programs\Cava\Cava.exe"


class DictRegistry:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.deleted = 0

    def get(self, name: str) -> str | None:
        return self.values.get(name)

    def set(self, name: str, value: str) -> None:
        self.values[name] = value

    def delete(self, name: str) -> None:
        self.deleted += 1
        self.values.pop(name, None)


def test_the_run_key_and_the_value_name() -> None:
    assert RUN_KEY == r"Software\Microsoft\Windows\CurrentVersion\Run"
    assert VALUE_NAME == "Cava"


def test_an_empty_registry_is_not_enabled() -> None:
    assert WindowsRunKeyAutostart(DictRegistry(), EXECUTABLE).is_enabled() is False


def test_enabling_writes_the_quoted_path_with_the_background_argument() -> None:
    registry = DictRegistry()
    autostart = WindowsRunKeyAutostart(registry, EXECUTABLE)

    autostart.set_enabled(True)

    assert registry.values == {"Cava": f'"{EXECUTABLE}" --background'}
    assert autostart.is_enabled() is True


def test_the_command_is_what_the_installer_task_writes() -> None:
    assert startup_command(r"C:\Cava\Cava.exe") == r'"C:\Cava\Cava.exe" --background'
    assert startup_command(str(PureWindowsPath(r"C:\Cava\Cava.exe"))) == r'"C:\Cava\Cava.exe" --background'


def test_disabling_removes_the_value_and_a_second_disable_does_not_raise() -> None:
    registry = DictRegistry()
    autostart = WindowsRunKeyAutostart(registry, EXECUTABLE)
    autostart.set_enabled(True)

    autostart.set_enabled(False)
    autostart.set_enabled(False)

    assert registry.values == {}
    assert autostart.is_enabled() is False


def test_a_value_from_another_install_path_is_stale_and_not_enabled() -> None:
    registry = DictRegistry()
    registry.values["Cava"] = r'"D:\Old\Cava.exe" --background'
    autostart = WindowsRunKeyAutostart(registry, EXECUTABLE)

    assert autostart.is_enabled() is False


def test_enabling_over_a_stale_value_rewrites_it() -> None:
    registry = DictRegistry()
    registry.values["Cava"] = r'"D:\Old\Cava.exe" --background'
    autostart = WindowsRunKeyAutostart(registry, EXECUTABLE)

    autostart.set_enabled(True)

    assert registry.values["Cava"] == f'"{EXECUTABLE}" --background'
    assert autostart.is_enabled() is True


def test_a_value_without_the_background_argument_is_not_enabled() -> None:
    registry = DictRegistry()
    registry.values["Cava"] = f'"{EXECUTABLE}"'

    assert WindowsRunKeyAutostart(registry, EXECUTABLE).is_enabled() is False


def test_the_comparison_ignores_the_case_of_the_windows_path() -> None:
    registry = DictRegistry()
    registry.values["Cava"] = f'"{EXECUTABLE.upper()}" --background'

    assert WindowsRunKeyAutostart(registry, EXECUTABLE).is_enabled() is True


def test_other_run_values_are_left_alone() -> None:
    registry = DictRegistry()
    registry.values["Other"] = "x"
    autostart = WindowsRunKeyAutostart(registry, EXECUTABLE)

    autostart.set_enabled(True)
    autostart.set_enabled(False)

    assert registry.values == {"Other": "x"}


def test_the_factory_returns_none_off_windows() -> None:
    assert create_autostart("linux", True, "x") is None
    assert create_autostart("darwin", True, "x") is None


def test_the_factory_returns_none_when_not_packaged_even_on_windows() -> None:
    assert create_autostart("win32", False, "x") is None


def test_the_factory_defaults_to_not_frozen_in_a_source_run() -> None:
    assert create_autostart("win32", None, Path("x")) is None


def test_importing_the_module_needs_no_winreg() -> None:
    import sys

    import cava.app.windows_autostart as module

    assert module is not None
    if sys.platform != "win32":
        assert "winreg" not in sys.modules
