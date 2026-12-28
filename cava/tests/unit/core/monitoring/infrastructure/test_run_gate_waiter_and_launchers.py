import logging
import threading
from uuid import UUID, uuid7

import pytest

from cava.core.monitoring.infrastructure.inline_run_launcher import DeferredRunLauncher, InlineRunLauncher
from cava.core.monitoring.infrastructure.threaded_run_launcher import ThreadedRunLauncher
from cava.core.monitoring.infrastructure.threading_run_gate import ThreadingRunGate
from cava.core.monitoring.infrastructure.threading_waiter import ThreadingWaiter


def test_the_gate_lets_one_holder_in_until_it_is_released() -> None:
    gate = ThreadingRunGate()

    assert gate.try_acquire() is True
    assert gate.try_acquire() is False
    gate.release()
    assert gate.try_acquire() is True


def test_releasing_a_gate_nobody_holds_is_harmless() -> None:
    gate = ThreadingRunGate()

    gate.release()

    assert gate.try_acquire() is True


def test_only_one_of_many_threads_gets_the_gate() -> None:
    gate, start, results = ThreadingRunGate(), threading.Barrier(8), []
    lock = threading.Lock()

    def contender() -> None:
        start.wait(timeout=10)
        got = gate.try_acquire()
        with lock:
            results.append(got)

    threads = [threading.Thread(target=contender) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert sorted(results) == [False] * 7 + [True]


def test_a_waiter_that_was_not_stopped_times_out_with_false() -> None:
    assert ThreadingWaiter().wait(0) is False


def test_a_stopped_waiter_answers_true_at_once_every_time() -> None:
    waiter = ThreadingWaiter()
    waiter.stop()

    assert waiter.wait(60) is True
    assert waiter.wait(60) is True


def test_a_stop_from_another_thread_ends_the_wait() -> None:
    waiter = ThreadingWaiter()
    answers: list[bool] = []
    waiting = threading.Thread(target=lambda: answers.append(waiter.wait(30)))
    waiting.start()

    waiter.stop()
    waiting.join(timeout=10)

    assert answers == [True]


class FakeThread:
    def __init__(self, work: object, name: str) -> None:
        self.work, self.name, self.started = work, name, False

    def start(self) -> None:
        self.started = True


def test_a_launch_hands_the_work_to_a_thread_named_after_the_run_and_starts_it() -> None:
    executed: list[UUID] = []
    made: list[FakeThread] = []

    def factory(work: object, name: str) -> FakeThread:
        made.append(FakeThread(work, name))
        return made[-1]

    launcher = ThreadedRunLauncher(executed.append, thread_factory=factory)
    run_id = uuid7()

    launcher.launch(run_id)

    [thread] = made
    assert (thread.started, executed) == (True, [])
    assert str(run_id) in thread.name
    assert callable(thread.work)
    thread.work()
    assert executed == [run_id]


def test_an_execution_error_is_logged_and_never_raised(caplog: pytest.LogCaptureFixture) -> None:
    made: list[FakeThread] = []

    def execute(run_id: UUID) -> None:
        raise RuntimeError("worker blew up")

    def factory(work: object, name: str) -> FakeThread:
        made.append(FakeThread(work, name))
        return made[-1]

    ThreadedRunLauncher(execute, thread_factory=factory).launch(uuid7())

    with caplog.at_level(logging.ERROR):
        assert callable(made[0].work)
        made[0].work()

    assert "ended with an error" in caplog.text


def test_the_default_launcher_runs_the_work_on_another_daemon_thread() -> None:
    done = threading.Event()
    seen: dict[str, bool] = {}

    def execute(run_id: UUID) -> None:
        current = threading.current_thread()
        seen.update(daemon=current.daemon, main=current is threading.main_thread())
        done.set()

    ThreadedRunLauncher(execute).launch(uuid7())

    assert done.wait(timeout=10)
    assert seen == {"daemon": True, "main": False}


def test_the_inline_launcher_runs_the_work_before_returning() -> None:
    executed: list[UUID] = []
    run_id = uuid7()

    InlineRunLauncher(executed.append).launch(run_id)

    assert executed == [run_id]


def test_the_deferred_launcher_holds_the_runs_until_run_all_and_then_forgets_them() -> None:
    executed: list[UUID] = []
    launcher = DeferredRunLauncher(executed.append)
    first, second = uuid7(), uuid7()

    launcher.launch(first)
    launcher.launch(second)

    assert (launcher.pending, executed) == ([first, second], [])
    launcher.run_all()
    assert (launcher.pending, executed) == ([], [first, second])
    launcher.run_all()
    assert executed == [first, second]
