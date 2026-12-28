import importlib

from cava.desktop.runtime import DesktopRuntime

__all__ = ["DesktopRuntime", "DesktopUnavailable", "main"]


class DesktopUnavailable(Exception):  # noqa: N818 - says why the window cannot open
    pass


def main(runtime: DesktopRuntime) -> int:
    """Opens the window and runs until "Sair"; the Qt shell is loaded here so importing the package needs no PySide6."""
    try:
        shell = importlib.import_module("cava.desktop.qt.app_shell")
    except ModuleNotFoundError as missing:
        if (missing.name or "").split(".")[0] not in {"PySide6", "shiboken6"} and not (missing.name or "").startswith(
            "cava.desktop.qt"
        ):
            raise
        raise DesktopUnavailable(f"the window is not available: {missing}") from missing
    exit_code: int = shell.run(runtime)
    return exit_code
