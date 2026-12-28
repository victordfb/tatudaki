import os
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

_ERROR_TEXT_LIMIT = 500


@dataclass(frozen=True, slots=True)
class CommandResult:
    exit_code: int
    error_text: str


class CommandRunner(Protocol):
    def run(self, arguments: Sequence[str], environment: Mapping[str, str], timeout_seconds: float) -> CommandResult:
        """Raises `subprocess.TimeoutExpired` or `OSError` when it cannot finish the command."""
        ...


class SubprocessCommandRunner:
    def run(self, arguments: Sequence[str], environment: Mapping[str, str], timeout_seconds: float) -> CommandResult:
        completed = subprocess.run(
            list(arguments),
            env={**os.environ, **environment},
            timeout=timeout_seconds,
            capture_output=True,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        error_text = completed.stderr.decode("utf-8", errors="replace").strip()
        return CommandResult(completed.returncode, error_text[:_ERROR_TEXT_LIMIT])
