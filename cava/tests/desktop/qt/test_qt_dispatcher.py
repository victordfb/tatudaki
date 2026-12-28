import logging
import threading

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication

from cava.desktop.qt.qt_dispatcher import QtDispatcher
from tests.qt_world import pump


def test_the_work_runs_off_the_ui_thread_and_the_result_comes_back_on_it(qapp: QApplication) -> None:
    dispatcher = QtDispatcher()
    threads: dict[str, int] = {}
    results: list[int] = []

    def work() -> int:
        threads["work"] = threading.get_ident()
        return 42

    def on_done(result: int) -> None:
        threads["callback"] = threading.get_ident()
        results.append(result)

    dispatcher.run_in_background(work, on_done)

    assert pump(qapp, lambda: bool(results))
    assert results == [42]
    assert threads["work"] != threading.get_ident()
    assert threads["callback"] == threading.get_ident()


def test_the_callback_is_not_called_before_the_event_loop_runs(qapp: QApplication) -> None:
    dispatcher = QtDispatcher()
    results: list[int] = []
    dispatcher.run_in_background(lambda: 1, results.append)

    assert dispatcher.wait_for_done(5000) is True
    assert results == []

    assert pump(qapp, lambda: bool(results))


def test_a_raising_work_is_logged_and_does_not_crash_and_later_work_still_runs(
    qapp: QApplication, caplog: pytest.LogCaptureFixture
) -> None:
    dispatcher = QtDispatcher()
    results: list[str] = []

    def failing() -> str:
        raise RuntimeError("worker blew up")

    with caplog.at_level(logging.ERROR, logger="cava.desktop"):
        dispatcher.run_in_background(failing, results.append)
        assert dispatcher.wait_for_done(5000) is True
        pump(qapp, lambda: False, seconds=0.05)

    assert results == []
    assert any(record.exc_info and "worker blew up" in str(record.exc_info[1]) for record in caplog.records)
    dispatcher.run_in_background(lambda: "ok", results.append)
    assert pump(qapp, lambda: results == ["ok"])


def test_a_raising_callback_is_logged_and_does_not_crash(qapp: QApplication, caplog: pytest.LogCaptureFixture) -> None:
    dispatcher = QtDispatcher()
    later: list[int] = []

    def on_done(result: int) -> None:
        raise ValueError("cannot show it")

    with caplog.at_level(logging.ERROR, logger="cava.desktop"):
        dispatcher.run_in_background(lambda: 1, on_done)
        dispatcher.wait_for_done(5000)
        pump(qapp, lambda: False, seconds=0.1)

    assert any(record.exc_info and "cannot show it" in str(record.exc_info[1]) for record in caplog.records)
    dispatcher.run_in_background(lambda: 2, later.append)
    assert pump(qapp, lambda: later == [2])


def test_wait_for_done_returns_true_when_nothing_is_running(qapp: QApplication) -> None:
    assert QtDispatcher().wait_for_done(1000) is True


def test_wait_for_done_waits_for_a_running_task(qapp: QApplication) -> None:
    dispatcher = QtDispatcher()
    release = threading.Event()
    finished = threading.Event()

    def work() -> int:
        release.wait(5)
        finished.set()
        return 1

    dispatcher.run_in_background(work, lambda result: None)
    assert dispatcher.wait_for_done(50) is False
    release.set()
    assert dispatcher.wait_for_done(5000) is True
    assert finished.is_set()


def test_several_tasks_all_deliver(qapp: QApplication) -> None:
    dispatcher = QtDispatcher()
    results: list[int] = []

    for number in range(10):
        dispatcher.run_in_background(lambda number=number: number, results.append)  # type: ignore[misc]

    assert pump(qapp, lambda: len(results) == 10)
    assert sorted(results) == list(range(10))
