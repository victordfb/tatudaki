import logging
import sys
import threading
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from cava.app.composition_root import build_source_connectors
from cava.app.desktop_launch import AppPaths, build_desktop_runtime
from cava.app.profile_browser_launcher import ProfileBrowserLauncher
from cava.app.source_homes import SOURCE_HOMES
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.shared_kernel.result import Err, Ok
from cava.desktop.browser_launcher import BrowserOpenFailed
from tests.desktop_world import a_clock

HOMES = {"kabum": "https://kabum.example/", "pichau": "https://pichau.example/"}
CHROMIUM = Path("chromium-bin") / "chrome"


class FakeProcess:
    def __init__(self) -> None:
        self.exit_code: int | None = None

    def poll(self) -> int | None:
        return self.exit_code


class Starter:
    def __init__(self, failure: OSError | None = None) -> None:
        self.commands: list[list[str]] = []
        self.processes: list[FakeProcess] = []
        self.failure = failure

    def __call__(self, command: list[str]) -> FakeProcess:
        if self.failure is not None:
            raise self.failure
        self.commands.append(command)
        process = FakeProcess()
        self.processes.append(process)
        return process


def build(
    tmp_path: Path, starter: Starter | None = None, located: Path | None = CHROMIUM
) -> tuple[ProfileBrowserLauncher, Starter]:
    used = Starter() if starter is None else starter
    return ProfileBrowserLauncher(tmp_path / "profiles", HOMES, lambda: located, used), used


def test_the_command_is_the_chromium_with_the_source_profile_no_first_run_and_the_home_page(tmp_path: Path) -> None:
    launcher, starter = build(tmp_path)

    assert launcher.open("kabum") == Ok(None)

    assert starter.commands == [
        [str(CHROMIUM), f"--user-data-dir={tmp_path / 'profiles' / 'kabum'}", "--no-first-run", HOMES["kabum"]]
    ]


def test_the_profile_folder_is_created(tmp_path: Path) -> None:
    launcher, _ = build(tmp_path)

    launcher.open("pichau")

    assert (tmp_path / "profiles" / "pichau").is_dir()


def test_each_source_uses_its_own_profile_and_home(tmp_path: Path) -> None:
    launcher, starter = build(tmp_path)

    launcher.open("kabum")
    launcher.open("pichau")

    assert [command[1] for command in starter.commands] == [
        f"--user-data-dir={tmp_path / 'profiles' / 'kabum'}",
        f"--user-data-dir={tmp_path / 'profiles' / 'pichau'}",
    ]
    assert [command[-1] for command in starter.commands] == [HOMES["kabum"], HOMES["pichau"]]


def test_nothing_is_open_until_a_browser_is_started(tmp_path: Path) -> None:
    launcher, starter = build(tmp_path)

    assert launcher.is_open("kabum") is False
    assert starter.commands == []


def test_the_browser_is_open_while_the_process_lives_and_closed_after(tmp_path: Path) -> None:
    launcher, starter = build(tmp_path)
    launcher.open("kabum")

    assert launcher.is_open("kabum") is True
    assert launcher.is_open("pichau") is False
    starter.processes[0].exit_code = 0
    assert launcher.is_open("kabum") is False


def test_a_process_that_exited_with_an_error_counts_as_closed(tmp_path: Path) -> None:
    launcher, starter = build(tmp_path)
    launcher.open("kabum")
    starter.processes[0].exit_code = 1

    assert launcher.is_open("kabum") is False


def test_opening_twice_while_open_starts_one_process_and_succeeds(tmp_path: Path) -> None:
    launcher, starter = build(tmp_path)

    assert launcher.open("kabum") == Ok(None)
    assert launcher.open("kabum") == Ok(None)

    assert len(starter.commands) == 1


def test_after_the_browser_is_closed_it_can_be_opened_again(tmp_path: Path) -> None:
    launcher, starter = build(tmp_path)
    launcher.open("kabum")
    starter.processes[0].exit_code = 0

    assert launcher.open("kabum") == Ok(None)

    assert len(starter.commands) == 2
    assert launcher.is_open("kabum") is True


def test_a_missing_chromium_is_a_failure_and_starts_nothing(tmp_path: Path) -> None:
    launcher, starter = build(tmp_path, located=None)

    result = launcher.open("kabum")

    assert isinstance(result, Err)
    assert isinstance(result.error, BrowserOpenFailed)
    assert starter.commands == []
    assert launcher.is_open("kabum") is False


def test_a_source_without_a_home_page_is_a_failure(tmp_path: Path) -> None:
    launcher, starter = build(tmp_path)

    result = launcher.open("loja-desconhecida")

    assert isinstance(result, Err)
    assert "loja-desconhecida" in result.error.message
    assert starter.commands == []


def test_a_process_that_cannot_start_is_a_failure_and_not_remembered(tmp_path: Path) -> None:
    launcher, _ = build(tmp_path, Starter(failure=PermissionError("denied")))

    result = launcher.open("kabum")

    assert isinstance(result, Err)
    assert "PermissionError" in result.error.message
    assert launcher.is_open("kabum") is False


def test_a_profile_folder_that_cannot_be_created_is_a_failure(tmp_path: Path) -> None:
    blocker = tmp_path / "profiles"
    blocker.write_text("a file where the folder should be", encoding="utf-8")
    launcher, starter = build(tmp_path)

    result = launcher.open("kabum")

    assert isinstance(result, Err)
    assert starter.commands == []


def test_the_failure_message_is_in_english_for_the_log() -> None:
    assert BrowserOpenFailed("x").message == "could not open the browser: x"


@pytest.fixture
def fresh_locator(monkeypatch: pytest.MonkeyPatch) -> object:
    from cava.app import profile_browser_launcher as module

    monkeypatch.setattr(module, "_located", None)
    return module


def fake_playwright(monkeypatch: pytest.MonkeyPatch, entries: list[str], path: str = "chromium-bin") -> None:
    import types

    class Chromium:
        executable_path = path

    class Playwright:
        chromium = Chromium()

    class Manager:
        def __enter__(self) -> Playwright:
            entries.append("entered")
            return Playwright()

        def __exit__(self, *exc: object) -> None:
            return None

    module = types.ModuleType("playwright.sync_api")
    module.sync_playwright = Manager  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "playwright.sync_api", module)


def test_the_default_locator_returns_none_when_playwright_cannot_answer(
    monkeypatch: pytest.MonkeyPatch, fresh_locator: object
) -> None:
    monkeypatch.setitem(sys.modules, "playwright.sync_api", None)

    assert fresh_locator.locate_playwright_chromium() is None  # type: ignore[attr-defined]


def test_a_locator_failure_logs_a_warning_with_the_exception_type_only(
    monkeypatch: pytest.MonkeyPatch, fresh_locator: object, caplog: pytest.LogCaptureFixture
) -> None:
    import types

    class Manager:
        def __enter__(self) -> None:
            raise FileNotFoundError("/secret/path/chrome-missing")

        def __exit__(self, *exc: object) -> None:
            return None

    module = types.ModuleType("playwright.sync_api")
    module.sync_playwright = Manager  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "playwright.sync_api", module)

    with caplog.at_level(logging.WARNING, logger="cava.app.profile_browser_launcher"):
        result = fresh_locator.locate_playwright_chromium()  # type: ignore[attr-defined]

    assert result is None
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    text = warnings[0].getMessage()
    assert "FileNotFoundError" in text
    assert "secret" not in text
    assert "chrome-missing" not in text
    assert warnings[0].exc_info is None


def test_a_located_chromium_is_cached_and_playwright_is_not_entered_again(
    monkeypatch: pytest.MonkeyPatch, fresh_locator: object
) -> None:
    entries: list[str] = []
    fake_playwright(monkeypatch, entries)

    first = fresh_locator.locate_playwright_chromium()  # type: ignore[attr-defined]
    second = fresh_locator.locate_playwright_chromium()  # type: ignore[attr-defined]

    assert first == second == Path("chromium-bin")
    assert entries == ["entered"]


def test_a_locator_failure_is_not_cached_and_is_tried_again(
    monkeypatch: pytest.MonkeyPatch, fresh_locator: object
) -> None:
    monkeypatch.setitem(sys.modules, "playwright.sync_api", None)
    assert fresh_locator.locate_playwright_chromium() is None  # type: ignore[attr-defined]
    entries: list[str] = []
    fake_playwright(monkeypatch, entries)

    assert fresh_locator.locate_playwright_chromium() == Path("chromium-bin")  # type: ignore[attr-defined]
    assert entries == ["entered"]


def test_concurrent_is_open_on_a_finished_process_never_raises_and_drops_the_entry(tmp_path: Path) -> None:
    launcher, starter = build(tmp_path)
    launcher.open("kabum")
    starter.processes[0].exit_code = 0
    workers = 8
    barrier = threading.Barrier(workers)
    results: list[bool] = []
    errors: list[BaseException] = []

    def probe() -> None:
        try:
            barrier.wait(timeout=10)
            results.append(launcher.is_open("kabum"))
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=probe) for _ in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert errors == []
    assert results == [False] * workers
    assert "kabum" not in launcher._processes


def test_a_process_that_finishes_between_the_lookup_and_the_removal_is_handled(tmp_path: Path) -> None:
    launcher, starter = build(tmp_path)
    launcher.open("kabum")
    process = starter.processes[0]

    def finish_and_let_another_caller_remove_it() -> int | None:
        launcher._processes.pop("kabum", None)
        return 0

    process.poll = finish_and_let_another_caller_remove_it  # type: ignore[method-assign]

    assert launcher.is_open("kabum") is False
    assert "kabum" not in launcher._processes


def test_the_five_registered_sources_all_have_a_home_page() -> None:
    sources = build_source_connectors(BrowserSettings(Path("profiles")), a_clock()).sources()

    assert {source.source_id.value for source in sources} == set(SOURCE_HOMES)


@pytest.mark.parametrize("source_id", sorted(SOURCE_HOMES))
def test_every_home_is_an_https_address_with_a_host(source_id: str) -> None:
    parts = urlsplit(SOURCE_HOMES[source_id])

    assert parts.scheme == "https"
    assert parts.hostname


def test_the_homes_belong_to_each_source() -> None:
    hosts = {source: urlsplit(home).hostname or "" for source, home in SOURCE_HOMES.items()}

    assert "kabum" in hosts["kabum"]
    assert "pichau" in hosts["pichau"]
    assert "terabyte" in hosts["terabyte"]
    assert "mercadolivre" in hosts["mercado-livre"]
    assert "amazon" in hosts["amazon-br"]
    assert "magazineluiza" in hosts["magazine-luiza"]


def test_the_desktop_runtime_carries_a_launcher_on_the_collectors_profile_folder(tmp_path: Path) -> None:
    runtime = build_desktop_runtime(AppPaths(tmp_path), clock=a_clock(), platform="linux", operator="victor")

    launcher = runtime.browser_launcher

    assert isinstance(launcher, ProfileBrowserLauncher)
    assert launcher.is_open("kabum") is False
    profiles = tmp_path / "browser-profiles"
    assert not profiles.exists() or not any(profiles.iterdir())
