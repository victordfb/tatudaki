from uuid import UUID

import pytest

from cava.core.monitoring.application.handlers.monitoring_run_starter import MonitoringRunStarter
from cava.core.monitoring.domain.monitoring_run import MonitoringRun, MonitoringRunId, RunStatus
from cava.core.monitoring.domain.schedule import Trigger
from cava.core.monitoring.infrastructure.in_memory import InMemoryMonitoringRunRepository
from cava.core.monitoring.infrastructure.threading_run_gate import ThreadingRunGate
from cava.core.shared_kernel.clock import FakeClock
from tests.monitoring_world import RecordingListener, sao_paulo

DUE = sao_paulo(27, 11)


class Launcher:
    def __init__(self, error: Exception | None = None) -> None:
        self.launched: list[UUID] = []
        self.error = error

    def launch(self, run_id: UUID) -> None:
        self.launched.append(run_id)
        if self.error is not None:
            raise self.error


class BrokenRuns(InMemoryMonitoringRunRepository):
    def add(self, run: MonitoringRun) -> None:
        raise RuntimeError("database is down")


class Fixture:
    def __init__(self, launcher: Launcher | None = None, runs: InMemoryMonitoringRunRepository | None = None) -> None:
        self.runs = runs or InMemoryMonitoringRunRepository()
        self.gate = ThreadingRunGate()
        self.launcher = launcher or Launcher()
        self.listener = RecordingListener()
        self.clock = FakeClock(sao_paulo(27, 11, 0, 20))
        self.starter = MonitoringRunStarter(self.runs, self.gate, self.launcher, self.listener, self.clock)


def test_a_free_gate_starts_the_run_stores_it_and_launches_it() -> None:
    fixture = Fixture()

    view = fixture.starter.request(Trigger.SCHEDULED, DUE)

    assert (view.status, view.trigger, view.due_at, view.started_at) == (
        "running",
        "scheduled",
        DUE,
        sao_paulo(27, 11, 0, 20),
    )
    stored = fixture.runs.get(MonitoringRunId(view.run_id))
    assert stored is not None
    assert stored.status is RunStatus.RUNNING
    assert fixture.launcher.launched == [view.run_id]
    assert fixture.gate.try_acquire() is False


def test_a_started_run_is_not_told_to_the_listener_until_it_ends() -> None:
    fixture = Fixture()

    fixture.starter.request(Trigger.SCHEDULED, DUE)

    assert fixture.listener.told == []


def test_a_busy_gate_records_the_run_as_skipped_and_launches_nothing() -> None:
    fixture = Fixture()
    assert fixture.gate.try_acquire()

    view = fixture.starter.request(Trigger.MANUAL, DUE)

    assert (view.status, view.skip_reason, view.trigger, view.started_at) == ("skipped", "overlap", "manual", None)
    assert fixture.launcher.launched == []
    assert fixture.runs.get(MonitoringRunId(view.run_id)) is not None
    assert fixture.listener.told == [view]


def test_a_skipped_run_leaves_the_gate_held_by_the_run_that_owns_it() -> None:
    fixture = Fixture()
    assert fixture.gate.try_acquire()

    fixture.starter.request(Trigger.SCHEDULED, DUE)

    assert fixture.gate.try_acquire() is False


def test_a_launcher_that_raises_releases_the_gate_and_fails_the_run() -> None:
    fixture = Fixture(Launcher(RuntimeError("no threads left: secret")))

    view = fixture.starter.request(Trigger.SCHEDULED, DUE)

    assert (view.status, view.failure_kind) == ("failed", "unexpected")
    assert view.failure_detail == "RuntimeError while launching the run"
    assert "secret" not in (view.failure_detail or "")
    stored = fixture.runs.get(MonitoringRunId(view.run_id))
    assert stored is not None
    assert stored.status is RunStatus.FAILED
    assert fixture.gate.try_acquire() is True
    assert fixture.listener.told == [view]


def test_a_repository_that_cannot_store_the_run_releases_the_gate_and_raises() -> None:
    fixture = Fixture(runs=BrokenRuns())

    with pytest.raises(RuntimeError, match="database is down"):
        fixture.starter.request(Trigger.SCHEDULED, DUE)

    assert fixture.gate.try_acquire() is True
    assert fixture.launcher.launched == []


def test_a_listener_that_raises_never_changes_the_skipped_run() -> None:
    fixture = Fixture()
    fixture.listener.error = RuntimeError("alert channel down")
    assert fixture.gate.try_acquire()

    view = fixture.starter.request(Trigger.SCHEDULED, DUE)

    assert view.status == "skipped"
    stored = fixture.runs.get(MonitoringRunId(view.run_id))
    assert stored is not None
    assert stored.status is RunStatus.SKIPPED
