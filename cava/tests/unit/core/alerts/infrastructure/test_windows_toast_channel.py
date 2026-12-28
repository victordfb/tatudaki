import base64
import subprocess
from collections.abc import Mapping, Sequence

import pytest

import cava.core.alerts.infrastructure.windows_toast_channel as toast_module
from cava.core.alerts.application.ports.alert_channel import AlertChannelFailure, AlertChannelUnavailable
from cava.core.alerts.infrastructure.command_runner import CommandResult
from cava.core.alerts.infrastructure.windows_toast_channel import (
    BODY_VARIABLE,
    TITLE_VARIABLE,
    WindowsToastChannel,
    encoded_toast_script,
)
from tests.alerts_world import an_alert


class FakeRunner:
    def __init__(self, result: CommandResult | None = None, error: Exception | None = None) -> None:
        self.result = result or CommandResult(0, "")
        self.error = error
        self.calls: list[tuple[tuple[str, ...], dict[str, str], float]] = []

    def run(self, arguments: Sequence[str], environment: Mapping[str, str], timeout_seconds: float) -> CommandResult:
        self.calls.append((tuple(arguments), dict(environment), timeout_seconds))
        if self.error is not None:
            raise self.error
        return self.result


def windows(runner: FakeRunner, **options: object) -> WindowsToastChannel:
    return WindowsToastChannel(runner, "win32", **options)  # type: ignore[arg-type]


def test_the_channel_is_named_windows() -> None:
    assert WindowsToastChannel.channel_id == "windows"
    assert windows(FakeRunner()).channel_id == "windows"


def test_it_can_be_built_on_any_platform_without_running_anything() -> None:
    runner = FakeRunner()

    for platform in ("darwin", "linux", "win32"):
        WindowsToastChannel(runner, platform)

    assert runner.calls == []


def test_the_default_platform_is_the_running_one() -> None:
    import sys

    channel = WindowsToastChannel(FakeRunner())

    assert channel._platform == sys.platform


@pytest.mark.parametrize("platform", ["darwin", "linux", "cygwin", "Win32", ""])
def test_on_another_platform_sending_is_unavailable_and_the_runner_is_not_called(platform: str) -> None:
    runner = FakeRunner()

    with pytest.raises(AlertChannelUnavailable):
        WindowsToastChannel(runner, platform).send(an_alert())

    assert runner.calls == []


def test_it_calls_powershell_with_the_fixed_arguments_and_the_encoded_script() -> None:
    runner = FakeRunner()

    windows(runner).send(an_alert())

    [(arguments, _, timeout)] = runner.calls
    assert arguments[:6] == (
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-EncodedCommand",
    )
    assert len(arguments) == 7
    assert arguments[6] == encoded_toast_script()
    assert timeout == 10.0


def test_the_executable_and_the_timeout_can_be_changed() -> None:
    runner = FakeRunner()

    windows(runner, executable="pwsh-test.exe", timeout_seconds=2.5).send(an_alert())

    [(arguments, _, timeout)] = runner.calls
    assert (arguments[0], timeout) == ("pwsh-test.exe", 2.5)


def test_the_title_and_the_body_travel_in_environment_variables_only() -> None:
    runner = FakeRunner()
    alert = an_alert(title="Connector stopped working: Pichau")

    windows(runner).send(alert)

    [(arguments, environment, _)] = runner.calls
    assert environment == {TITLE_VARIABLE: "Cava", BODY_VARIABLE: "Connector stopped working: Pichau"}
    assert (TITLE_VARIABLE, BODY_VARIABLE) == ("CAVA_TOAST_TITLE", "CAVA_TOAST_BODY")
    assert not any("Pichau" in argument for argument in arguments)


@pytest.mark.parametrize(
    "hostile", ['"; Remove-Item x #', "$(Remove-Item x)", "`whoami`", "'; exit 1; '", "<text>&amp;</text>", "a\nb"]
)
def test_alert_text_that_looks_like_code_never_reaches_the_command_line_or_the_script(hostile: str) -> None:
    runner = FakeRunner()

    windows(runner).send(an_alert(title=hostile))

    [(arguments, environment, _)] = runner.calls
    assert environment[BODY_VARIABLE] == hostile.strip()
    for argument in arguments:
        assert hostile.strip() not in argument
    assert hostile.strip() not in _decoded_script()
    assert arguments[6] == encoded_toast_script()


def test_the_script_is_base64_of_utf16_little_endian_and_round_trips() -> None:
    encoded = encoded_toast_script()

    raw = base64.b64decode(encoded, validate=True)

    assert encoded.isascii()
    assert raw.decode("utf-16-le") == _decoded_script()
    assert raw.decode("utf-16-le") == toast_module._SCRIPT
    assert len(raw) % 2 == 0


def test_the_script_reads_the_text_from_the_environment_and_escapes_it_before_it_becomes_xml() -> None:
    script = _decoded_script()

    assert "$env:CAVA_TOAST_TITLE" in script
    assert "$env:CAVA_TOAST_BODY" in script
    assert script.count("SecurityElement]::Escape") == 2
    assert "ToastGeneric" in script
    assert "CreateToastNotifier" in script
    assert "powershell.exe" in script  # the AppId of Windows PowerShell


def test_a_successful_run_returns_without_error() -> None:
    windows(FakeRunner(CommandResult(0, "ignored warning"))).send(an_alert())


def test_a_non_zero_exit_is_a_channel_failure_with_the_code_and_the_error_text() -> None:
    with pytest.raises(AlertChannelFailure, match=r"exited with 1: boom"):
        windows(FakeRunner(CommandResult(1, "boom"))).send(an_alert())


def test_a_timeout_is_a_channel_failure_chained_to_the_timeout() -> None:
    timeout = subprocess.TimeoutExpired("powershell.exe", 10)

    with pytest.raises(AlertChannelFailure) as caught:
        windows(FakeRunner(error=timeout)).send(an_alert())

    assert caught.value.__cause__ is timeout
    assert "did not finish" in str(caught.value)


@pytest.mark.parametrize("error", [FileNotFoundError(2, "No such file"), PermissionError(13, "denied"), OSError("x")])
def test_an_os_error_is_a_channel_failure(error: OSError) -> None:
    with pytest.raises(AlertChannelFailure, match="cannot start") as caught:
        windows(FakeRunner(error=error)).send(an_alert())

    assert caught.value.__cause__ is error


def test_an_error_that_is_not_about_starting_the_process_is_not_hidden() -> None:
    with pytest.raises(ValueError, match="bug"):
        windows(FakeRunner(error=ValueError("bug"))).send(an_alert())


def _decoded_script() -> str:
    return base64.b64decode(encoded_toast_script()).decode("utf-16-le")
