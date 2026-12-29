import importlib
import sys
from pathlib import Path
from typing import Any, Protocol

from cava.desktop.browser_port import AutostartPort

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Cava"
BACKGROUND_ARGUMENT = "--background"


class RunRegistry(Protocol):
    """The values of the per-user Run key."""

    def get(self, name: str) -> str | None: ...

    def set(self, name: str, value: str) -> None: ...

    def delete(self, name: str) -> None:
        """Deleting a value that is not there is not an error."""
        ...


def startup_command(executable: Path | str) -> str:
    return f'"{executable}" {BACKGROUND_ARGUMENT}'


class WindowsRunKeyAutostart:
    """Starts Cava with Windows, in the tray: `HKCU\\...\\Run`, value `Cava`."""

    def __init__(self, registry: RunRegistry, executable: Path | str) -> None:
        self._registry = registry
        self._command = startup_command(executable)

    def is_enabled(self) -> bool:
        stored = self._registry.get(VALUE_NAME)
        return stored is not None and stored.casefold() == self._command.casefold()

    def set_enabled(self, enabled: bool) -> None:
        if enabled:
            self._registry.set(VALUE_NAME, self._command)
        else:
            self._registry.delete(VALUE_NAME)


class _WinRegistry:
    def __init__(self) -> None:
        self._winreg: Any = importlib.import_module("winreg")

    def get(self, name: str) -> str | None:
        winreg = self._winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                value, _kind = winreg.QueryValueEx(key, name)
        except FileNotFoundError:
            return None
        return str(value)

    def set(self, name: str, value: str) -> None:
        winreg = self._winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

    def delete(self, name: str) -> None:
        winreg = self._winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, name)
        except FileNotFoundError:
            return


def create_autostart(
    platform: str = sys.platform, frozen: bool | None = None, executable: Path | str | None = None
) -> AutostartPort | None:
    """The Windows autostart, only for the packaged app; None everywhere else, where the toggle stays disabled."""
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    if platform != "win32" or not is_frozen:
        return None
    return WindowsRunKeyAutostart(_WinRegistry(), sys.executable if executable is None else executable)
