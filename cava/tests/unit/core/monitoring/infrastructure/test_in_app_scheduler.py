import logging
import threading

import pytest

from cava.core.monitoring.application.commands.tick_schedule import TickSchedule
from cava.core.monitoring.infrastructure.in_app_scheduler import TICK_INTERVAL_SECONDS, InAppScheduler
from cava.core.shared_kernel.clock import FakeClock
from cava.core.shared_kernel.messaging import Request
from cava.core.shared_kernel.result import Err, Ok, Result
from tests.monitoring_world import sao_paulo


class FakeWaiter:
    """Answers a script of "not stopped" waits, then "stopped"; never sleeps."""

    def __init__(self, waits_before_stop: int) -> None:
        self._remaining = waits_before_stop
        self.asked: list[float] = []
        self.stopped = False

    def wait(self, seconds: float) -> bool:
        self.asked.append(seconds)
        if self._remaining == 0:
            return True
        self._remaining -= 1
        return False

    def stop(self) -> None:
        self.stopped = True


class RecordingMediator:
    def __init__(self, fail_on: tuple[int, ...] = ()) -> None:
        self.sent: list[Request[object, object]] = []
        self.threads: list[threading.Thread] = []
        self._fail_on = fail_on

    def send[R, E](self, request: Request[R, E]) -> Result[R, E]:
        self.sent.append(request)
        self.threads.append(threading.current_thread())
        if len(self.sent) in self._fail_on:
            raise RuntimeError("tick failed")
        return Ok(None)  # type: ignore[arg-type]


def scheduler_with(waiter: FakeWaiter, mediator: RecordingMediator, interval: float | None = None) -> InAppScheduler:
    clock = FakeClock(sao_paulo(27, 11))
    if interval is None:
        return InAppScheduler(mediator, clock, waiter)
    return InAppScheduler(mediator, clock, waiter, tick_interval=interval)


def test_the_tick_interval_is_thirty_seconds_by_default() -> None:
    waiter, mediator = FakeWaiter(2), RecordingMediator()
    scheduler = scheduler_with(waiter, mediator)

    scheduler.start()
    scheduler.stop()

    assert TICK_INTERVAL_SECONDS == 30.0
    assert waiter.asked == [30.0, 30.0, 30.0]


def test_start_sends_the_starting_tick_once_on_the_calling_thread_then_ticks_through_the_waiter() -> None:
    waiter, mediator = FakeWaiter(3), RecordingMediator()
    scheduler = scheduler_with(waiter, mediator, interval=5.0)

    scheduler.start()
    scheduler.stop()

    assert mediator.sent == [TickSchedule(starting=True), TickSchedule(), TickSchedule(), TickSchedule()]
    assert mediator.threads[0] is threading.current_thread()
    assert all(thread is not threading.current_thread() for thread in mediator.threads[1:])
    assert all(thread.daemon for thread in mediator.threads[1:])
    assert waiter.asked == [5.0] * 4


def test_the_catch_up_decision_is_made_before_the_loop_starts() -> None:
    waiter, mediator = FakeWaiter(0), RecordingMediator()
    scheduler = scheduler_with(waiter, mediator)

    scheduler.start()

    assert mediator.sent[0] == TickSchedule(starting=True)
    scheduler.stop()


def test_stop_stops_the_waiter_and_ends_the_thread() -> None:
    waiter, mediator = FakeWaiter(0), RecordingMediator()
    scheduler = scheduler_with(waiter, mediator)
    scheduler.start()

    scheduler.stop()

    assert waiter.stopped is True
    assert not any(thread.name == "monitoring-scheduler" and thread.is_alive() for thread in threading.enumerate())


def test_stop_before_start_is_harmless() -> None:
    waiter = FakeWaiter(0)

    scheduler_with(waiter, RecordingMediator()).stop()

    assert waiter.stopped is True


def test_starting_twice_sends_one_starting_tick_and_runs_one_loop() -> None:
    waiter, mediator = FakeWaiter(1), RecordingMediator()
    scheduler = scheduler_with(waiter, mediator)

    scheduler.start()
    scheduler.start()
    scheduler.stop()

    assert mediator.sent.count(TickSchedule(starting=True)) == 1


def test_a_tick_that_raises_is_logged_and_does_not_end_the_loop(caplog: pytest.LogCaptureFixture) -> None:
    waiter, mediator = FakeWaiter(3), RecordingMediator(fail_on=(2,))
    scheduler = scheduler_with(waiter, mediator)

    with caplog.at_level(logging.ERROR):
        scheduler.start()
        scheduler.stop()

    assert len(mediator.sent) == 4
    assert "tick" in caplog.text


def test_a_starting_tick_that_raises_is_logged_and_the_loop_still_starts(caplog: pytest.LogCaptureFixture) -> None:
    waiter, mediator = FakeWaiter(2), RecordingMediator(fail_on=(1,))
    scheduler = scheduler_with(waiter, mediator)

    with caplog.at_level(logging.ERROR):
        scheduler.start()
        scheduler.stop()

    assert mediator.sent == [TickSchedule(starting=True), TickSchedule(), TickSchedule()]
    assert caplog.records


def test_an_error_result_from_the_mediator_is_not_an_exception() -> None:
    class ErrMediator(RecordingMediator):
        def send[R, E](self, request: Request[R, E]) -> Result[R, E]:
            super().send(request)
            return Err(None)  # type: ignore[arg-type]

    waiter, mediator = FakeWaiter(1), ErrMediator()
    scheduler = scheduler_with(waiter, mediator)

    scheduler.start()
    scheduler.stop()

    assert len(mediator.sent) == 2
