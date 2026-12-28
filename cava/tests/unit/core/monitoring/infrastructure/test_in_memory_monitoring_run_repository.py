from uuid import UUID

import pytest

from cava.core.monitoring.domain.monitoring_run import MonitoringRun, MonitoringRunId, RunStatus, SkipReason
from cava.core.monitoring.domain.schedule import Trigger
from cava.core.monitoring.infrastructure.in_memory import InMemoryMonitoringRunRepository
from tests.monitoring_world import completed_source, failed_source, sao_paulo


def started(day: int, hour: int, run_id: UUID | None = None) -> MonitoringRun:
    run = MonitoringRun.due(
        Trigger.SCHEDULED, sao_paulo(day, hour), None if run_id is None else MonitoringRunId(run_id)
    )
    return run.started(sao_paulo(day, hour, 0, 5))


def test_an_added_run_is_read_back() -> None:
    repository = InMemoryMonitoringRunRepository()
    run = started(27, 11)

    repository.add(run)

    assert repository.get(run.run_id) == run
    assert repository.get(MonitoringRunId.new()) is None


def test_a_skipped_run_can_be_added() -> None:
    repository = InMemoryMonitoringRunRepository()
    skipped = MonitoringRun.skipped(Trigger.SCHEDULED, sao_paulo(27, 17), SkipReason.OVERLAP)

    repository.add(skipped)

    assert repository.get(skipped.run_id) == skipped


def test_a_finished_run_cannot_be_added_and_a_run_cannot_be_added_twice() -> None:
    repository = InMemoryMonitoringRunRepository()
    run = started(27, 11)

    with pytest.raises(ValueError, match="only a running or skipped"):
        repository.add(run.finish(sao_paulo(27, 12)))
    repository.add(run)
    with pytest.raises(ValueError, match="already stored"):
        repository.add(run)


def test_a_running_run_is_finished_once() -> None:
    repository = InMemoryMonitoringRunRepository()
    run = started(27, 11)
    repository.add(run)
    finished = run.finish(sao_paulo(27, 12), (completed_source(), failed_source()))

    repository.save(finished)

    assert repository.get(run.run_id) == finished
    with pytest.raises(ValueError, match="cannot be saved"):
        repository.save(finished)


def test_a_run_that_is_not_stored_or_was_skipped_cannot_be_saved() -> None:
    repository = InMemoryMonitoringRunRepository()
    with pytest.raises(ValueError, match="not stored"):
        repository.save(started(27, 11).finish(sao_paulo(27, 12)))
    skipped = MonitoringRun.skipped(Trigger.SCHEDULED, sao_paulo(27, 17), SkipReason.OVERLAP)
    repository.add(skipped)
    with pytest.raises(ValueError, match="skipped"):
        repository.save(started(27, 17, skipped.run_id.value).finish(sao_paulo(27, 18)))


def test_recent_runs_are_newest_due_first_then_by_id() -> None:
    repository = InMemoryMonitoringRunRepository()
    low, high = sorted((MonitoringRunId.new().value, MonitoringRunId.new().value))
    early, tied_low, tied_high = started(27, 8), started(27, 11, low), started(27, 11, high)
    for run in (tied_low, early, tied_high):
        repository.add(run)

    assert repository.list_recent(10) == (tied_high, tied_low, early)
    assert repository.list_recent(2) == (tied_high, tied_low)


def test_the_running_runs_are_those_not_finished_oldest_first() -> None:
    repository = InMemoryMonitoringRunRepository()
    first, second, done = started(27, 8), started(27, 11), started(27, 14)
    for run in (second, done, first):
        repository.add(run)
    repository.save(done.finish(sao_paulo(27, 15)))

    assert repository.running() == (first, second)


def test_the_latest_due_time_counts_skipped_runs() -> None:
    repository = InMemoryMonitoringRunRepository()
    assert repository.latest_due_at() is None
    repository.add(started(27, 11))
    repository.add(MonitoringRun.skipped(Trigger.SCHEDULED, sao_paulo(27, 17), SkipReason.OVERLAP))

    assert repository.latest_due_at() == sao_paulo(27, 17)


def test_the_latest_completed_run_is_the_one_that_started_last_among_completed_and_partially_failed() -> None:
    repository = InMemoryMonitoringRunRepository()
    assert repository.latest_completed() is None
    completed, partial, failed, skipped = started(27, 8), started(27, 11), started(27, 14), started(27, 17)
    for run in (completed, partial, failed, skipped):
        repository.add(run)
    repository.save(completed.finish(sao_paulo(27, 9), (completed_source(),)))
    repository.save(partial.finish(sao_paulo(27, 12), (completed_source(), failed_source())))
    repository.save(failed.finish(sao_paulo(27, 15), (failed_source(),)))
    repository.add(MonitoringRun.skipped(Trigger.SCHEDULED, sao_paulo(27, 20), SkipReason.OVERLAP))

    latest = repository.latest_completed()

    assert latest is not None
    assert (latest.run_id, latest.status) == (partial.run_id, RunStatus.PARTIALLY_FAILED)
    assert repository.running() == (skipped,)


def test_a_failed_or_running_run_alone_is_no_completed_run() -> None:
    repository = InMemoryMonitoringRunRepository()
    failed = started(27, 8)
    repository.add(failed)
    repository.add(started(27, 11))
    repository.save(failed.interrupted(sao_paulo(27, 9)))

    assert repository.latest_completed() is None
