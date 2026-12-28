import json
import subprocess
import threading
from collections.abc import Iterable, Mapping
from pathlib import Path

import pytest

from cava.app.playwright_browser_installer import BROWSERS_VARIABLE, COMPLETE_MARKER, PlaywrightBrowserInstaller
from cava.desktop.browser_port import Failed, Installed
from cava.desktop.messages import BROWSER_CANCELLED, BROWSER_OFFLINE

REVISION = "1234"
SHELL_REVISION = "5678"


class FakeProcess:
    """Prints its lines at once; `finish_after` polls of `wait` later it exits with `code` (never, when None)."""

    def __init__(self, output: Iterable[str], code: int | None, finish_after: int = 0) -> None:
        self._output = list(output)
        self._code = code
        self._finish_after = finish_after
        self.waits = 0
        self.terminated = False

    def lines(self) -> Iterable[str]:
        return iter(self._output)

    def wait(self, timeout: float) -> int:
        self.waits += 1
        if self.terminated:
            return -15
        if self._code is not None and self.waits > self._finish_after:
            return self._code
        raise subprocess.TimeoutExpired("node", timeout)

    def terminate(self) -> None:
        self.terminated = True


class Starter:
    def __init__(self, process: FakeProcess | None = None, error: OSError | None = None) -> None:
        self.process = process
        self.error = error
        self.commands: list[list[str]] = []
        self.environments: list[Mapping[str, str]] = []

    def __call__(self, command: list[str], env: Mapping[str, str]) -> FakeProcess:
        self.commands.append(command)
        self.environments.append(env)
        if self.error is not None:
            raise self.error
        assert self.process is not None
        return self.process


def write_browsers_json(driver: Path, *entries: tuple[str, str]) -> Path:
    driver.mkdir(parents=True, exist_ok=True)
    document = {"comment": "x", "browsers": [{"name": name, "revision": revision} for name, revision in entries]}
    (driver / "browsers.json").write_text(json.dumps(document), encoding="utf-8")
    return driver / "cli.js"


def installer_for(
    tmp_path: Path,
    starter: Starter | None = None,
    cli: Path | None = None,
    timeout: float = 5.0,
) -> tuple[PlaywrightBrowserInstaller, Path]:
    browsers = tmp_path / "browsers"
    cli_path = (
        cli
        if cli is not None
        else write_browsers_json(
            tmp_path / "driver/package",
            ("chromium", REVISION),
            ("chromium-headless-shell", SHELL_REVISION),
            ("firefox", "9"),
        )
    )
    installer = PlaywrightBrowserInstaller(
        browsers,
        starter=starter or Starter(FakeProcess([], 0)),
        locate_driver=lambda: ("node.exe", str(cli_path)),
        driver_environment=lambda: {"DRIVER": "1", BROWSERS_VARIABLE: "somewhere-else"},
        timeout_seconds=timeout,
        poll_seconds=0.001,
    )
    return installer, browsers


def mark(browsers: Path, folder: str) -> None:
    complete = browsers / folder / COMPLETE_MARKER
    complete.parent.mkdir(parents=True, exist_ok=True)
    complete.write_text("", encoding="utf-8")


def test_an_empty_browsers_folder_is_not_installed(tmp_path: Path) -> None:
    installer, _browsers = installer_for(tmp_path)

    assert installer.is_installed() is False


def test_the_marker_of_every_wanted_revision_means_installed(tmp_path: Path) -> None:
    installer, browsers = installer_for(tmp_path)
    mark(browsers, f"chromium-{REVISION}")
    mark(browsers, f"chromium_headless_shell-{SHELL_REVISION}")

    assert installer.is_installed() is True


def test_only_one_of_the_two_chromium_folders_is_not_enough(tmp_path: Path) -> None:
    installer, browsers = installer_for(tmp_path)
    mark(browsers, f"chromium-{REVISION}")

    assert installer.is_installed() is False


def test_a_stale_revision_folder_does_not_count(tmp_path: Path) -> None:
    installer, browsers = installer_for(tmp_path)
    mark(browsers, "chromium-1000")
    mark(browsers, "chromium_headless_shell-1000")

    assert installer.is_installed() is False


def test_a_revision_folder_without_the_marker_does_not_count(tmp_path: Path) -> None:
    installer, browsers = installer_for(tmp_path)
    (browsers / f"chromium-{REVISION}").mkdir(parents=True)
    (browsers / f"chromium_headless_shell-{SHELL_REVISION}").mkdir(parents=True)

    assert installer.is_installed() is False


def test_without_a_readable_browsers_json_any_chromium_marker_counts(tmp_path: Path) -> None:
    installer, browsers = installer_for(tmp_path, cli=tmp_path / "nowhere" / "cli.js")
    assert installer.is_installed() is False

    mark(browsers, "chromium-777")

    assert installer.is_installed() is True


def test_a_browsers_json_that_is_not_json_falls_back_to_the_loose_check(tmp_path: Path) -> None:
    driver = tmp_path / "driver"
    driver.mkdir()
    (driver / "browsers.json").write_text("{nope", encoding="utf-8")
    installer, browsers = installer_for(tmp_path, cli=driver / "cli.js")
    mark(browsers, "chromium_headless_shell-5")

    assert installer.is_installed() is True


def test_a_browsers_json_without_chromium_falls_back_to_the_loose_check(tmp_path: Path) -> None:
    cli = write_browsers_json(tmp_path / "driver", ("firefox", "1"))
    installer, browsers = installer_for(tmp_path, cli=cli)
    assert installer.is_installed() is False

    mark(browsers, "chromium-3")

    assert installer.is_installed() is True


def test_the_fallback_ignores_other_browsers(tmp_path: Path) -> None:
    installer, browsers = installer_for(tmp_path, cli=tmp_path / "nowhere" / "cli.js")
    mark(browsers, "firefox-1")

    assert installer.is_installed() is False


def test_install_runs_the_driver_cli_with_node_and_reports_each_line(tmp_path: Path) -> None:
    process = FakeProcess(["Downloading Chromium 1/3", "", "Downloading Chromium 2/3", "  done  "], 0)
    starter = Starter(process)
    installer, browsers = installer_for(tmp_path, starter)
    seen: list[str] = []

    outcome = installer.install(seen.append, threading.Event())

    assert outcome == Installed()
    assert seen == ["Downloading Chromium 1/3", "Downloading Chromium 2/3", "done"]
    assert starter.commands == [["node.exe", str(tmp_path / "driver/package/cli.js"), "install", "chromium"]]
    assert browsers.is_dir()


def test_the_environment_points_playwright_at_the_browsers_folder_and_keeps_the_driver_variables(
    tmp_path: Path,
) -> None:
    starter = Starter(FakeProcess([], 0))
    installer, browsers = installer_for(tmp_path, starter)

    installer.install(lambda line: None, threading.Event())

    environment = starter.environments[0]
    assert environment[BROWSERS_VARIABLE] == str(browsers)
    assert environment["DRIVER"] == "1"


def test_a_failing_exit_code_reports_the_last_output_line(tmp_path: Path) -> None:
    installer, _browsers = installer_for(tmp_path, Starter(FakeProcess(["starting", "Error: disk is full"], 1)))

    outcome = installer.install(lambda line: None, threading.Event())

    assert outcome == Failed("Error: disk is full")


def test_a_failing_exit_code_without_output_names_the_code(tmp_path: Path) -> None:
    installer, _browsers = installer_for(tmp_path, Starter(FakeProcess([], 3)))

    outcome = installer.install(lambda line: None, threading.Event())

    assert isinstance(outcome, Failed)
    assert "3" in outcome.reason


@pytest.mark.parametrize(
    "line",
    ["getaddrinfo ENOTFOUND cdn.playwright.dev", "Error: connect ECONNREFUSED 1.2.3.4", "Network is unreachable"],
)
def test_a_network_failure_says_there_is_no_connection(tmp_path: Path, line: str) -> None:
    installer, _browsers = installer_for(tmp_path, Starter(FakeProcess(["x", line], 1)))

    assert installer.install(lambda value: None, threading.Event()) == Failed(BROWSER_OFFLINE)


def test_a_cancel_terminates_the_process_and_says_cancelado(tmp_path: Path) -> None:
    process = FakeProcess(["Downloading"], None)
    installer, _browsers = installer_for(tmp_path, Starter(process))
    cancel = threading.Event()
    cancel.set()

    outcome = installer.install(lambda line: None, cancel)

    assert outcome == Failed(BROWSER_CANCELLED) == Failed("cancelado")
    assert process.terminated is True


def test_a_cancel_during_the_download_stops_it(tmp_path: Path) -> None:
    process = FakeProcess([], None)
    installer, _browsers = installer_for(tmp_path, Starter(process))
    cancel = threading.Event()
    timer = threading.Timer(0.05, cancel.set)
    timer.start()

    outcome = installer.install(lambda line: None, cancel)

    timer.join()
    assert outcome == Failed("cancelado")
    assert process.terminated is True


def test_a_timeout_terminates_the_process_and_says_cancelado(tmp_path: Path) -> None:
    process = FakeProcess([], None)
    installer, _browsers = installer_for(tmp_path, Starter(process), timeout=0.02)

    outcome = installer.install(lambda line: None, threading.Event())

    assert outcome == Failed("cancelado")
    assert process.terminated is True


def test_a_process_that_cannot_start_is_a_failure_not_an_exception(tmp_path: Path) -> None:
    installer, _browsers = installer_for(tmp_path, Starter(error=FileNotFoundError(2, "No such file")))

    outcome = installer.install(lambda line: None, threading.Event())

    assert outcome == Failed("No such file")


def test_a_driver_that_cannot_be_located_is_a_failure(tmp_path: Path) -> None:
    def missing() -> tuple[str, str]:
        raise FileNotFoundError(2, "driver is gone")

    installer = PlaywrightBrowserInstaller(tmp_path / "b", starter=Starter(), locate_driver=missing)

    assert installer.install(lambda line: None, threading.Event()) == Failed("driver is gone")


def test_a_finished_process_is_waited_for_until_it_exits(tmp_path: Path) -> None:
    process = FakeProcess(["a"], 0, finish_after=3)
    installer, _browsers = installer_for(tmp_path, Starter(process))

    assert installer.install(lambda line: None, threading.Event()) == Installed()

    assert process.waits == 4
    assert process.terminated is False
