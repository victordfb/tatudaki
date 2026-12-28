import os
import subprocess
from typing import Any

import pytest

from cava.core.alerts.infrastructure.command_runner import CommandResult, SubprocessCommandRunner


class FakeSubprocess:
    def __init__(self, completed: subprocess.CompletedProcess[bytes] | None = None, error: Exception | None = None):
        self.completed = completed or subprocess.CompletedProcess([], 0, b"", b"")
        self.error = error
        self.calls: list[tuple[list[str], dict[str, Any]]] = []

    def __call__(self, arguments: list[str], **options: Any) -> subprocess.CompletedProcess[bytes]:
        self.calls.append((arguments, options))
        if self.error is not None:
            raise self.error
        return self.completed


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeSubprocess:
    fake = FakeSubprocess()
    monkeypatch.setattr(subprocess, "run", fake)
    return fake


def test_it_runs_the_arguments_with_the_timeout_and_captures_the_output_without_a_shell(fake: FakeSubprocess) -> None:
    result = SubprocessCommandRunner().run(("tool", "-x", "a b"), {}, 7.5)

    [(arguments, options)] = fake.calls
    assert arguments == ["tool", "-x", "a b"]
    assert options["timeout"] == 7.5
    assert options["capture_output"] is True
    assert options["check"] is False
    assert not options.get("shell", False)
    assert options["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)
    assert result == CommandResult(0, "")


def test_the_extra_environment_is_added_to_the_current_one_and_wins(
    fake: FakeSubprocess, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CAVA_TEST_KEPT", "kept")
    monkeypatch.setenv("CAVA_TEST_OVERRIDDEN", "old")

    SubprocessCommandRunner().run(("tool",), {"CAVA_TEST_OVERRIDDEN": "new", "CAVA_TEST_ADDED": "added"}, 1.0)

    environment = fake.calls[0][1]["env"]
    assert (environment["CAVA_TEST_KEPT"], environment["CAVA_TEST_OVERRIDDEN"]) == ("kept", "new")
    assert environment["CAVA_TEST_ADDED"] == "added"
    assert os.environ["CAVA_TEST_OVERRIDDEN"] == "old"  # the process environment is not changed


def test_the_exit_code_and_the_trimmed_error_text_come_back(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeSubprocess(subprocess.CompletedProcess([], 3, b"out", b"  bad thing \r\n"))
    monkeypatch.setattr(subprocess, "run", fake)

    assert SubprocessCommandRunner().run(("tool",), {}, 1.0) == CommandResult(3, "bad thing")


def test_the_error_text_is_cut_and_undecodable_bytes_are_replaced(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeSubprocess(subprocess.CompletedProcess([], 1, b"", b"\xff" + b"x" * 2000))
    monkeypatch.setattr(subprocess, "run", fake)

    result = SubprocessCommandRunner().run(("tool",), {}, 1.0)

    assert len(result.error_text) == 500
    assert result.error_text.startswith("\ufffd")


@pytest.mark.parametrize("error", [subprocess.TimeoutExpired("tool", 1), FileNotFoundError("tool")])
def test_a_timeout_or_a_missing_program_propagates_for_the_channel_to_translate(
    error: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(subprocess, "run", FakeSubprocess(error=error))

    with pytest.raises(type(error)):
        SubprocessCommandRunner().run(("tool",), {}, 1.0)
