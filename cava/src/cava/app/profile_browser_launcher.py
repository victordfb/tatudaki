import logging
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Protocol

from cava.core.shared_kernel.result import Err, Ok, Result
from cava.desktop.browser_launcher import BrowserOpenFailed


class RunningProcess(Protocol):
    def poll(self) -> int | None: ...


_logger = logging.getLogger(__name__)
_located: Path | None = None


def locate_playwright_chromium() -> Path | None:
    """The Chromium that `playwright install chromium` downloaded; Playwright is imported only here.

    The first success is cached; a failure is logged (exception type only) and tried again next time.
    """
    global _located
    if _located is not None:
        return _located
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            _located = Path(playwright.chromium.executable_path)
            return _located
    except Exception as error:
        _logger.warning("could not locate the Playwright Chromium: %s", type(error).__name__)
        return None


def start_detached(command: list[str]) -> RunningProcess:
    return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class ProfileBrowserLauncher:
    """Starts Chromium as a plain process on a source's persistent profile folder, at the source's home page."""

    def __init__(
        self,
        profiles_directory: Path,
        homes: Mapping[str, str],
        locate_chromium: Callable[[], Path | None] = locate_playwright_chromium,
        start_process: Callable[[list[str]], RunningProcess] = start_detached,
    ) -> None:
        self._profiles_directory = profiles_directory
        self._homes = homes
        self._locate_chromium = locate_chromium
        self._start_process = start_process
        self._processes: dict[str, RunningProcess] = {}

    def is_open(self, source_id: str) -> bool:
        process = self._processes.get(source_id)
        if process is None:
            return False
        if process.poll() is None:
            return True
        self._processes.pop(source_id, None)
        return False

    def open(self, source_id: str) -> Result[None, BrowserOpenFailed]:
        home = self._homes.get(source_id)
        if home is None:
            return Err(BrowserOpenFailed(f"no home page is known for {source_id}"))
        if self.is_open(source_id):
            return Ok(None)
        executable = self._locate_chromium()
        if executable is None:
            return Err(BrowserOpenFailed("the Playwright Chromium was not found"))
        profile = self._profiles_directory / source_id
        try:
            profile.mkdir(parents=True, exist_ok=True)
            process = self._start_process([str(executable), f"--user-data-dir={profile}", "--no-first-run", home])
        except OSError as error:
            return Err(BrowserOpenFailed(f"{type(error).__name__} while starting the browser"))
        self._processes[source_id] = process
        return Ok(None)
