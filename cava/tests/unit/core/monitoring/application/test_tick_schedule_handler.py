from datetime import datetime, time
from uuid import UUID

import pytest

from cava.core.monitoring.application.commands.run_monitoring_now import RunMonitoringNow
from cava.core.monitoring.application.commands.tick_schedule import ScheduleTicked, TickSchedule
from cava.core.monitoring.application.handlers.monitoring_run_starter import MonitoringRunStarter
from cava.core.monitoring.application.handlers.run_monitoring_now_handler import RunMonitoringNowHandler
from cava.core.monitoring.application.handlers.tick_schedule_handler import TickScheduleHandler
from cava.core.monitoring.domain.monitoring_run import (
    FAILURE_INTERRUPTED,
    MonitoringRun,
    MonitoringRunId,
    RunStatus,
    SkipReason,
)
from cava.core.monitoring.domain.schedule import RunTimes, Trigger
from cava.core.monitoring.infrastructure.in_memory import InMemoryMonitoringRunRepository
from cava.core.monitoring.infrastructure.inline_run_launcher import DeferredRunLauncher
from cava.core.monitoring.infrastructure.static_schedule_settings import StaticScheduleSettings
from cava.core.monitoring.infrastructure.threading_run_gate import ThreadingRunGate
from cava.core.shared_kernel.clock import FakeClock
from cava.core.shared_kernel.result import Ok
from tests.monitoring_world import RecordingListener, sao_paulo


class World:
    """A schedule over memory; a launched run waits in the launcher until a test lets it go."""

    def __init__(self, now: datetime, times: RunTimes | None = None) -> None:
        self.clock = FakeClock(now)
        self.runs = InMemoryMonitoringRunRepository()
        self.gate = ThreadingRunGate()
        self.launcher = DeferredRunLauncher(lambda run_id: self.finish(run_id))
        self.listener = RecordingListener()
        starter = MonitoringRunStarter(self.runs, self.gate, self.launcher, self.listener, self.clock)
        self.tick_handler = TickScheduleHandler(
            self.runs, starter, StaticScheduleSettings(times or RunTimes.default()), self.clock
        )
        self.now_handler = RunMonitoringNowHandler(starter, self.clock)

    def finish(self, run_id: UUID) -> None:
        """What a worker does when the run is over: store the end and free the gate."""
        run = self.runs.get(MonitoringRunId(run_id))
        assert run is not None
        self.runs.save(run.finish(self.clock.now(), ()))
        self.gate.release()

    def history(self, completed_at: datetime, *, status: RunStatus = RunStatus.COMPLETED) -> MonitoringRun:
        """A run of the past: due and started at `completed_at`, finished a minute later."""
        run = MonitoringRun.due(Trigger.SCHEDULED, completed_at).started(completed_at)
        self.runs.add(run)
        finished = run.finish(completed_at.replace(minute=completed_at.minute + 1), ())
        if status is RunStatus.FAILED:
            finished = run.interrupted(completed_at.replace(minute=completed_at.minute + 1))
        self.runs.save(finished)
        return finished

    def tick(self, *, starting: bool = False) -> ScheduleTicked:
        result = self.tick_handler.handle(TickSchedule(starting=starting))
        assert isinstance(result, Ok)
        return result.value

    def at(self, day: int, hour: int, minute: int = 0, second: int = 0) -> None:
        self.clock.set(sao_paulo(day, hour, minute, second))


def test_scenario_two_the_pc_was_off_and_the_app_starts_with_exactly_one_catch_up_run() -> None:
    world = World(sao_paulo(27, 15, 30))
    world.history(sao_paulo(27, 11))

    ticked = world.tick(starting=True)

    assert ticked.run is not None
    assert (ticked.run.trigger, ticked.run.status, ticked.run.due_at) == ("catch_up", "running", sao_paulo(27, 15, 30))
    assert world.launcher.pending == [ticked.run.run_id]
    world.launcher.run_all()
    world.at(27, 15, 30, 30)
    assert world.tick().run is None
    assert len(world.runs.list_recent(10)) == 2


def test_after_the_catch_up_the_next_scheduled_run_is_the_next_future_slot() -> None:
    world = World(sao_paulo(27, 15, 30))
    world.history(sao_paulo(27, 11))
    world.tick(starting=True)
    world.launcher.run_all()

    world.at(27, 16, 59, 59)
    assert world.tick().run is None
    world.at(27, 17, 0, 10)
    ticked = world.tick()

    assert ticked.run is not None
    assert (ticked.run.trigger, ticked.run.due_at, ticked.run.status) == ("scheduled", sao_paulo(27, 17), "running")


def test_starting_the_morning_after_the_last_slot_run_starts_nothing() -> None:
    world = World(sao_paulo(28, 7))
    world.history(sao_paulo(27, 20))

    assert world.tick(starting=True) == ScheduleTicked(0, None)
    assert world.launcher.pending == []


@pytest.mark.parametrize(("now", "starts"), [(sao_paulo(27, 12, 59), False), (sao_paulo(27, 14), True)])
def test_the_catch_up_starts_at_the_run_time_and_not_a_moment_before(now: datetime, starts: bool) -> None:
    world = World(now)
    world.history(sao_paulo(27, 11))

    assert (world.tick(starting=True).run is not None) is starts


def test_the_very_first_start_is_a_catch_up_run() -> None:
    world = World(sao_paulo(27, 9))

    ticked = world.tick(starting=True)

    assert ticked.run is not None
    assert ticked.run.trigger == "catch_up"


@pytest.mark.parametrize("status", [RunStatus.FAILED, RunStatus.SKIPPED, RunStatus.RUNNING])
def test_a_history_with_no_completed_run_still_owes_a_catch_up(status: RunStatus) -> None:
    world = World(sao_paulo(27, 12))
    due = sao_paulo(27, 11)
    match status:
        case RunStatus.FAILED:
            world.history(due, status=RunStatus.FAILED)
        case RunStatus.SKIPPED:
            world.runs.add(MonitoringRun.skipped(Trigger.SCHEDULED, due, SkipReason.OVERLAP))
        case _:
            world.runs.add(MonitoringRun.due(Trigger.SCHEDULED, due).started(due))

    ticked = world.tick(starting=True)

    assert ticked.run is not None
    assert ticked.run.trigger == "catch_up"


def test_a_scheduled_tick_on_a_slot_starts_the_run_due_at_the_slot() -> None:
    world = World(sao_paulo(27, 14, 0, 20))
    world.history(sao_paulo(27, 11))

    ticked = world.tick()

    assert ticked.run is not None
    assert (ticked.run.trigger, ticked.run.due_at, ticked.run.started_at) == (
        "scheduled",
        sao_paulo(27, 14),
        sao_paulo(27, 14, 0, 20),
    )


def test_a_slot_already_recorded_is_never_started_again() -> None:
    world = World(sao_paulo(27, 14, 0, 20))
    world.history(sao_paulo(27, 11))
    world.tick()
    world.launcher.run_all()

    world.at(27, 14, 5)

    assert world.tick().run is None
    assert len(world.launcher.pending) == 0


def test_scenario_three_a_slot_that_comes_due_while_a_run_is_going_is_recorded_as_skipped() -> None:
    world = World(sao_paulo(27, 14, 0, 5))
    world.history(sao_paulo(27, 11))
    world.tick()
    [running_id] = world.launcher.pending
    running_before = world.runs.get(MonitoringRunId(running_id))

    world.at(27, 17, 0, 5)
    ticked = world.tick()

    assert ticked.run is not None
    skipped = ticked.run
    assert (skipped.status, skipped.skip_reason, skipped.trigger, skipped.due_at) == (
        "skipped",
        "overlap",
        "scheduled",
        sao_paulo(27, 17),
    )
    assert (skipped.started_at, skipped.finished_at, skipped.sources, skipped.lists) == (None, None, (), ())
    assert world.runs.get(MonitoringRunId(running_id)) == running_before
    assert world.launcher.pending == [running_id]
    assert world.listener.told == [skipped]


def test_when_the_run_in_progress_ends_nothing_starts_for_the_skipped_slot() -> None:
    world = World(sao_paulo(27, 14, 0, 5))
    world.history(sao_paulo(27, 11))
    world.tick()
    world.at(27, 17, 0, 5)
    world.tick()

    world.launcher.run_all()
    world.at(27, 17, 30)

    assert world.tick().run is None
    assert world.launcher.pending == []
    assert [run.status for run in world.runs.list_recent(10)][:2] == [RunStatus.SKIPPED, RunStatus.COMPLETED]


def test_several_slots_pending_in_one_tick_start_one_catch_up_run() -> None:
    world = World(sao_paulo(27, 17, 10))
    world.history(sao_paulo(27, 11))

    ticked = world.tick()

    assert ticked.run is not None
    assert (ticked.run.trigger, ticked.run.due_at) == ("catch_up", sao_paulo(27, 17, 10))
    assert len(world.launcher.pending) == 1


def test_a_run_now_while_a_run_is_going_is_skipped_with_the_manual_trigger() -> None:
    world = World(sao_paulo(27, 14, 0, 5))
    world.history(sao_paulo(27, 11))
    world.tick()
    world.at(27, 14, 20)

    result = world.now_handler.handle(RunMonitoringNow())

    assert isinstance(result, Ok)
    assert (result.value.status, result.value.trigger, result.value.skip_reason) == ("skipped", "manual", "overlap")
    assert result.value.due_at == sao_paulo(27, 14, 20)


def test_a_run_now_with_nothing_going_starts_a_manual_run_through_the_same_gate() -> None:
    world = World(sao_paulo(27, 14, 20))

    result = world.now_handler.handle(RunMonitoringNow())

    assert isinstance(result, Ok)
    assert (result.value.status, result.value.trigger, result.value.due_at) == (
        "running",
        "manual",
        sao_paulo(27, 14, 20),
    )
    assert world.launcher.pending == [result.value.run_id]
    assert world.gate.try_acquire() is False
    assert isinstance(world.now_handler.handle(RunMonitoringNow()), Ok)
    assert world.runs.list_recent(10)[0].status is RunStatus.SKIPPED


def test_starting_finishes_every_run_left_running_as_interrupted_and_keeps_the_rows() -> None:
    world = World(sao_paulo(27, 15, 30))
    world.history(sao_paulo(27, 8))
    dead = MonitoringRun.due(Trigger.SCHEDULED, sao_paulo(27, 14)).started(sao_paulo(27, 14, 0, 3))
    world.runs.add(dead)

    ticked = world.tick(starting=True)

    assert ticked.interrupted_runs == 1
    stored = world.runs.get(dead.run_id)
    assert stored is not None
    assert (stored.status, stored.failure_kind, stored.finished_at) == (
        RunStatus.FAILED,
        FAILURE_INTERRUPTED,
        sao_paulo(27, 15, 30),
    )
    assert ticked.run is not None
    assert [run.run_id.value for run in world.runs.running()] == [ticked.run.run_id]
    assert len(world.runs.list_recent(10)) == 3


def test_a_run_left_running_is_closed_before_the_catch_up_is_decided() -> None:
    world = World(sao_paulo(27, 9))
    world.runs.add(MonitoringRun.due(Trigger.SCHEDULED, sao_paulo(27, 8)).started(sao_paulo(27, 8, 0, 3)))

    ticked = world.tick(starting=True)

    assert ticked.interrupted_runs == 1
    assert ticked.run is not None
    assert ticked.run.status == "running"


def test_a_tick_that_is_not_starting_never_touches_a_running_run() -> None:
    world = World(sao_paulo(27, 12))
    running = MonitoringRun.due(Trigger.SCHEDULED, sao_paulo(27, 11)).started(sao_paulo(27, 11, 0, 3))
    world.runs.add(running)

    ticked = world.tick()

    assert ticked == ScheduleTicked(0, None)
    assert world.runs.get(running.run_id) == running


def test_a_clock_that_went_backwards_starts_nothing() -> None:
    world = World(sao_paulo(27, 9))
    world.history(sao_paulo(27, 14))

    assert world.tick() == ScheduleTicked(0, None)


def test_the_run_times_of_the_settings_decide_the_slots() -> None:
    world = World(sao_paulo(27, 21, 0, 4), RunTimes((time(9, 30), time(21))))
    world.history(sao_paulo(27, 9, 30))

    ticked = world.tick()

    assert ticked.run is not None
    assert ticked.run.due_at == sao_paulo(27, 21)
