import threading
from collections.abc import Callable
from typing import Any

from cava.desktop.browser_port import Failed, Installed, InstallOutcome
from cava.desktop.browser_setup_view_model import BrowserSetupViewModel
from cava.desktop.dispatcher import ImmediateDispatcher
from cava.desktop.messages import BROWSER_STATE


class FakeInstaller:
    def __init__(self, installed: bool = False, outcome: InstallOutcome | None = None) -> None:
        self.installed = installed
        self.outcome: InstallOutcome = outcome if outcome is not None else Installed()
        self.installs = 0
        self.lines: tuple[str, ...] = ()
        self.cancels: list[threading.Event] = []
        self.raises: Exception | None = None
        self.on_install: Callable[[threading.Event], None] | None = None

    def is_installed(self) -> bool:
        return self.installed

    def install(self, on_progress: Callable[[str], None], cancel: threading.Event) -> InstallOutcome:
        self.installs += 1
        self.cancels.append(cancel)
        for line in self.lines:
            on_progress(line)
        if self.on_install is not None:
            self.on_install(cancel)
        if self.raises is not None:
            raise self.raises
        if isinstance(self.outcome, Installed):
            self.installed = True
        return self.outcome


class HeldDispatcher:
    def __init__(self) -> None:
        self.pending: list[tuple[Any, Any]] = []

    def run_in_background(self, work: Any, on_done: Any) -> None:
        self.pending.append((work, on_done))

    def run_all(self) -> None:
        while self.pending:
            work, done = self.pending.pop(0)
            done(work())


def test_with_chromium_installed_the_state_is_done_and_no_process_starts() -> None:
    installer = FakeInstaller(installed=True)
    model = BrowserSetupViewModel(installer, ImmediateDispatcher())

    assert model.state == "done"
    model.start()

    assert installer.installs == 0
    assert model.state == "done"


def test_without_chromium_the_state_is_pending() -> None:
    model = BrowserSetupViewModel(FakeInstaller(), ImmediateDispatcher())

    assert model.state == "pending"
    assert model.text == BROWSER_STATE["pending"]


def test_a_download_ends_done_and_keeps_the_last_progress_line() -> None:
    installer = FakeInstaller()
    installer.lines = ("1/3", "2/3", "3/3")
    model = BrowserSetupViewModel(installer, ImmediateDispatcher())

    model.start()

    assert model.state == "done"
    assert model.progress == "3/3"
    assert installer.installs == 1
    assert model.failure is None


def test_a_failed_download_shows_the_reason_in_pt_br() -> None:
    installer = FakeInstaller(outcome=Failed("Sem conexão. Verifique a internet e tente novamente."))
    model = BrowserSetupViewModel(installer, ImmediateDispatcher())

    model.start()

    assert model.state == "failed"
    assert model.failure == "Sem conexão. Verifique a internet e tente novamente."
    assert model.text == "Não foi possível baixar o navegador: Sem conexão. Verifique a internet e tente novamente."


def test_trying_again_after_a_failure_downloads_again_and_clears_the_failure() -> None:
    installer = FakeInstaller(outcome=Failed("x"))
    model = BrowserSetupViewModel(installer, ImmediateDispatcher())
    model.start()
    installer.outcome = Installed()

    model.start()

    assert model.state == "done"
    assert model.failure is None
    assert installer.installs == 2


def test_an_installer_that_raises_is_a_failure_not_a_crash() -> None:
    installer = FakeInstaller()
    installer.raises = RuntimeError("boom")
    model = BrowserSetupViewModel(installer, ImmediateDispatcher())

    model.start()

    assert model.state == "failed"
    assert model.failure


def test_a_second_start_while_downloading_does_nothing() -> None:
    installer = FakeInstaller()
    held = HeldDispatcher()
    model = BrowserSetupViewModel(installer, held)

    model.start()
    model.start()

    assert model.state == "downloading"
    assert len(held.pending) == 1
    held.run_all()
    assert installer.installs == 1


def test_cancelling_sets_the_event_the_installer_received() -> None:
    installer = FakeInstaller()
    held = HeldDispatcher()
    model = BrowserSetupViewModel(installer, held)
    model.start()
    seen: list[bool] = []
    installer.on_install = lambda cancel: seen.append(cancel.is_set())

    model.cancel()
    held.run_all()

    assert seen == [True]


def test_a_new_download_gets_a_fresh_cancel_event() -> None:
    installer = FakeInstaller(outcome=Failed("cancelado"))
    model = BrowserSetupViewModel(installer, ImmediateDispatcher())
    model.start()
    model.cancel()
    installer.outcome = Installed()

    model.start()

    assert installer.cancels[0] is not installer.cancels[1]
    assert installer.cancels[1].is_set() is False


def test_listeners_hear_the_states_in_order() -> None:
    model = BrowserSetupViewModel(FakeInstaller(), ImmediateDispatcher())
    heard: list[str] = []
    model.add_listener(lambda: heard.append(model.state))

    model.start()

    assert heard == ["downloading", "done"]
