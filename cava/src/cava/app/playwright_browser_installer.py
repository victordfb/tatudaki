import json
import logging
import subprocess
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Protocol

from cava.desktop.browser_port import Failed, Installed, InstallOutcome
from cava.desktop.messages import BROWSER_CANCELLED, BROWSER_OFFLINE

_logger = logging.getLogger(__name__)

BROWSERS_VARIABLE = "PLAYWRIGHT_BROWSERS_PATH"
INSTALL_TIMEOUT_SECONDS = 20 * 60
POLL_SECONDS = 0.2
COMPLETE_MARKER = "INSTALLATION_COMPLETE"
_CHROMIUM_FAMILIES = ("chromium", "chromium-headless-shell")
_NETWORK_WORDS = ("getaddrinfo", "enotfound", "econnrefused", "econnreset", "etimedout", "network", "socket", "proxy")


class RunningProcess(Protocol):
    def lines(self) -> Iterable[str]: ...

    def wait(self, timeout: float) -> int:
        """The exit code; raises `subprocess.TimeoutExpired` while the process still runs."""
        ...

    def terminate(self) -> None: ...


class ProcessStarter(Protocol):
    def __call__(self, command: list[str], env: Mapping[str, str]) -> RunningProcess: ...


class DriverLocator(Protocol):
    def __call__(self) -> tuple[str, str]:
        """The Node executable and the Playwright `cli.js` of the bundled driver."""
        ...


class _PopenProcess:
    def __init__(self, command: list[str], env: Mapping[str, str]) -> None:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._process = subprocess.Popen(
            command,
            env=dict(env),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=flags,
        )

    def lines(self) -> Iterable[str]:
        assert self._process.stdout is not None
        return iter(self._process.stdout)

    def wait(self, timeout: float) -> int:
        return self._process.wait(timeout)

    def terminate(self) -> None:
        self._process.terminate()
        try:
            self._process.wait(5)
        except subprocess.TimeoutExpired:
            self._process.kill()


def _bundled_driver() -> tuple[str, str]:
    from playwright._impl._driver import compute_driver_executable

    return compute_driver_executable()


def _bundled_driver_env() -> dict[str, str]:
    from playwright._impl._driver import get_driver_env

    return dict(get_driver_env())


class PlaywrightBrowserInstaller:
    """Chromium downloaded by the bundled Playwright driver into one folder under the user data directory."""

    def __init__(
        self,
        browsers_directory: Path,
        starter: ProcessStarter = _PopenProcess,
        locate_driver: DriverLocator = _bundled_driver,
        driver_environment: Callable[[], Mapping[str, str]] = _bundled_driver_env,
        timeout_seconds: float = INSTALL_TIMEOUT_SECONDS,
        poll_seconds: float = POLL_SECONDS,
    ) -> None:
        self._browsers = browsers_directory
        self._start = starter
        self._locate_driver = locate_driver
        self._driver_environment = driver_environment
        self._timeout = timeout_seconds
        self._poll = poll_seconds

    def is_installed(self) -> bool:
        revisions = self._wanted_revisions()
        if revisions is None:
            return any(self._browsers.glob(f"chromium*-*/{COMPLETE_MARKER}"))
        return all(
            (self._browsers / f"{folder}-{revision}" / COMPLETE_MARKER).is_file() for folder, revision in revisions
        )

    def install(self, on_progress: Callable[[str], None], cancel: threading.Event) -> InstallOutcome:
        try:
            node, cli = self._locate_driver()
            self._browsers.mkdir(parents=True, exist_ok=True)
            env = {**self._driver_environment(), BROWSERS_VARIABLE: str(self._browsers)}
            process = self._start([node, cli, "install", "chromium"], env)
        except OSError as error:
            _logger.exception("The browser download could not start")
            return Failed(error.strerror or str(error))
        last_lines: list[str] = []

        def read() -> None:
            for raw in process.lines():
                line = raw.strip()
                if line:
                    last_lines.append(line)
                    on_progress(line)

        reader = threading.Thread(target=read, name="chromium-download-output", daemon=True)
        reader.start()
        deadline = time.monotonic() + self._timeout
        while True:
            if cancel.is_set() or time.monotonic() > deadline:
                process.terminate()
                reader.join(2)
                return Failed(BROWSER_CANCELLED)
            try:
                code = process.wait(self._poll)
            except subprocess.TimeoutExpired:
                continue
            break
        reader.join(5)
        if code == 0:
            return Installed()
        return Failed(_reason(last_lines, code))

    def _wanted_revisions(self) -> list[tuple[str, str]] | None:
        try:
            _node, cli = self._locate_driver()
            document = json.loads((Path(cli).parent / "browsers.json").read_text(encoding="utf-8"))
            found = [
                (str(entry["name"]).replace("-", "_"), str(entry["revision"]))
                for entry in document["browsers"]
                if entry["name"] in _CHROMIUM_FAMILIES
            ]
        except OSError, ValueError, KeyError, TypeError:
            return None
        return found or None


def _reason(last_lines: list[str], code: int) -> str:
    text = " ".join(last_lines[-5:]).lower()
    if any(word in text for word in _NETWORK_WORDS):
        return BROWSER_OFFLINE
    return last_lines[-1] if last_lines else f"o instalador terminou com o código {code}"
