from uuid import uuid7

import pytest

from cava.core.monitoring.application.handlers.list_monitoring_runs_handler import ListMonitoringRunsHandler
from cava.core.monitoring.application.queries.list_monitoring_runs import InvalidMonitoringQuery, ListMonitoringRuns
from cava.core.monitoring.domain.monitoring_run import ListResult, MonitoringRun, SkipReason
from cava.core.monitoring.domain.schedule import Trigger
from cava.core.monitoring.infrastructure.in_memory import InMemoryMonitoringRunRepository
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from tests.monitoring_world import completed_source, failed_source, sao_paulo


def stored(runs: InMemoryMonitoringRunRepository, day: int, hour: int) -> MonitoringRun:
    run = MonitoringRun.due(Trigger.SCHEDULED, sao_paulo(day, hour)).started(sao_paulo(day, hour, 0, 5))
    runs.add(run)
    return run


def test_the_history_is_newest_first_with_skipped_runs_in_it() -> None:
    runs = InMemoryMonitoringRunRepository()
    old, newer = stored(runs, 26, 20), stored(runs, 27, 8)
    runs.save(old.finish(sao_paulo(26, 21)))
    runs.save(newer.finish(sao_paulo(27, 9)))
    skipped = MonitoringRun.skipped(Trigger.SCHEDULED, sao_paulo(27, 11), SkipReason.OVERLAP)
    runs.add(skipped)

    result = ListMonitoringRunsHandler(runs).handle(ListMonitoringRuns())

    assert isinstance(result, Ok)
    assert [(view.run_id, view.status) for view in result.value] == [
        (skipped.run_id.value, "skipped"),
        (newer.run_id.value, "completed"),
        (old.run_id.value, "completed"),
    ]


def test_a_view_shows_the_times_the_trigger_and_the_results() -> None:
    runs = InMemoryMonitoringRunRepository()
    run = stored(runs, 27, 11)
    list_id, plan_id = uuid7(), uuid7()
    runs.save(
        run.finish(
            sao_paulo(27, 11, 40),
            (completed_source("Kabum"), failed_source("Terabyte")),
            (ListResult.replanned(list_id, "Upgrade", plan_id, Money.of("99.90"), is_complete=False),),
        )
    )

    result = ListMonitoringRunsHandler(runs).handle(ListMonitoringRuns(limit=50))

    assert isinstance(result, Ok)
    [view] = result.value
    assert (view.status, view.trigger, view.due_at, view.started_at, view.finished_at) == (
        "partially_failed",
        "scheduled",
        sao_paulo(27, 11),
        sao_paulo(27, 11, 0, 5),
        sao_paulo(27, 11, 40),
    )
    assert (view.skip_reason, view.failure_kind) == (None, None)
    assert [(source.source, source.status, source.failure_kind) for source in view.sources] == [
        ("Kabum", "completed", None),
        ("Terabyte", "failed", "timeout"),
    ]
    [replanned] = view.lists
    assert (replanned.shopping_list_id, replanned.buy_plan_id, replanned.real_total, replanned.is_complete) == (
        list_id,
        plan_id,
        Money.of("99.90"),
        False,
    )


def test_the_limit_keeps_the_newest_runs() -> None:
    runs = InMemoryMonitoringRunRepository()
    for hour in (8, 11, 14):
        stored(runs, 27, hour)

    result = ListMonitoringRunsHandler(runs).handle(ListMonitoringRuns(limit=2))

    assert isinstance(result, Ok)
    assert [view.due_at for view in result.value] == [sao_paulo(27, 14), sao_paulo(27, 11)]


def test_an_empty_history_is_an_empty_list() -> None:
    assert ListMonitoringRunsHandler(InMemoryMonitoringRunRepository()).handle(ListMonitoringRuns()) == Ok(())


@pytest.mark.parametrize("limit", [0, -1])
def test_a_limit_below_one_is_invalid_input_and_not_an_exception(limit: int) -> None:
    result = ListMonitoringRunsHandler(InMemoryMonitoringRunRepository()).handle(ListMonitoringRuns(limit=limit))

    assert result == Err(InvalidMonitoringQuery((f"the limit must be at least 1, got {limit}",)))
    assert isinstance(result, Err)
    assert "limit must be at least 1" in result.error.message


def test_the_default_limit_is_fifty() -> None:
    assert ListMonitoringRuns().limit == 50
