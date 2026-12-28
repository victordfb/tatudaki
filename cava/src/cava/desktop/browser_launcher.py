from dataclasses import dataclass
from typing import Protocol

from cava.core.shared_kernel.result import Result


@dataclass(frozen=True, slots=True)
class BrowserOpenFailed:
    """The one generic failure of opening a browser: the launcher says why in `reason`, the screen shows
    a fixed pt-BR text (see `cava.desktop.messages`) and never the reason itself."""

    reason: str

    @property
    def message(self) -> str:
        return f"could not open the browser: {self.reason}"


class BrowserLauncher(Protocol):
    """A visible browser on a source's own profile, for a person to clear a human check by hand (BR-COL-8)."""

    def open(self, source_id: str) -> Result[None, BrowserOpenFailed]: ...

    def is_open(self, source_id: str) -> bool: ...
