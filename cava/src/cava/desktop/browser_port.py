import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class Installed:
    pass


@dataclass(frozen=True, slots=True)
class Failed:
    reason: str  # already in pt-BR, or the last line the installer printed


type InstallOutcome = Installed | Failed


class BrowserInstaller(Protocol):
    def is_installed(self) -> bool: ...

    def install(self, on_progress: Callable[[str], None], cancel: threading.Event) -> InstallOutcome:
        """Blocks until the download ends; `cancel` set from another thread stops it with `Failed("cancelado")`."""
        ...


class AutostartPort(Protocol):
    def is_enabled(self) -> bool: ...

    def set_enabled(self, enabled: bool) -> None: ...
