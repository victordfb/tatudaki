import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import contextlib
from collections.abc import Callable, Iterator
from typing import Any

import pytest


@pytest.fixture(scope="session")
def qapp() -> Any:
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    existing = QApplication.instance()
    return existing if isinstance(existing, QApplication) else QApplication([])


@pytest.fixture
def tray_calls(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """The real tray icon is never shown or notified in tests: those two calls are replaced by counters."""
    from cava.desktop.qt.tray import Tray

    calls = {"show": 0, "notify": 0}

    def show(self: Tray) -> None:
        calls["show"] += 1

    def notify(self: Tray, text: str) -> None:
        calls["notify"] += 1

    monkeypatch.setattr(Tray, "show", show)
    monkeypatch.setattr(Tray, "notify", notify)
    return calls


@pytest.fixture
def make_shell(qapp: Any, tray_calls: dict[str, int]) -> Iterator[Callable[..., Any]]:
    from cava.desktop.qt.app_shell import AppShell

    shells: list[AppShell] = []

    def build(runtime: Any, with_tray: bool = False) -> AppShell:
        shell = AppShell(runtime, qapp, with_tray=with_tray)
        shells.append(shell)
        return shell

    yield build
    for shell in shells:
        with contextlib.suppress(RuntimeError, TypeError):
            qapp.aboutToQuit.disconnect(shell.shutdown)
        shell.window.allow_exit()
        shell.window.close()
        shell.window.deleteLater()
        shell.dispatcher.wait_for_done(1000)
    qapp.processEvents()
