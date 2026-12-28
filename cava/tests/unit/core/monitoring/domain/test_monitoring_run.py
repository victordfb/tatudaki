from collections.abc import Callable
from datetime import datetime
from uuid import uuid7

import pytest

from cava.core.monitoring.domain.monitoring_run import (
    FAILURE_INTERRUPTED,
    ListOutcome,
    ListResult,
    MonitoringRun,
    MonitoringRunId,
    RunStatus,
    SkipReason,
    SourceResult,
    SourceStatus,
)
from cava.core.monitoring.domain.schedule import Trigger
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money

DUE = datetime(2026, 12, 27, 11, 0, tzinfo=BUSINESS_TIME_ZONE)
STARTED = datetime(2026, 12, 27, 11, 0, 20, tzinfo=BUSINESS_TIME_ZONE)
FINISHED = datetime(2026, 12, 27, 11, 40, tzinfo=BUSINESS_TIME_ZONE)


def done(source: str = "Kabum") -> SourceResult:
    return SourceResult(source, SourceStatus.COMPLETED, snapshots=3)


def broken(source: str = "Terabyte") -> SourceResult:
    return SourceResult(source, SourceStatus.FAILED, failure_kind="timeout", failure_detail="slow")


def replanned(name: str = "Upgrade") -> ListResult:
    return ListResult.replanned(uuid7(), name, uuid7(), Money.of("100.00"), is_complete=True)


def running() -> MonitoringRun:
    return MonitoringRun.due(Trigger.SCHEDULED, DUE).started(STARTED)


def test_a_due_run_is_running_and_has_not_started_until_started() -> None:
    run = MonitoringRun.due(Trigger.SCHEDULED, DUE)

    assert (run.status, run.started_at, run.finished_at) == (RunStatus.RUNNING, None, None)
    assert run.started(STARTED).started_at == STARTED


def test_a_run_gets_a_time_ordered_id_unless_given_one() -> None:
    given = MonitoringRunId.new()

    assert MonitoringRun.due(Trigger.MANUAL, DUE, given).run_id == given
    assert MonitoringRun.due(Trigger.MANUAL, DUE).run_id != MonitoringRun.due(Trigger.MANUAL, DUE).run_id


def test_a_skipped_run_has_a_reason_and_did_nothing() -> None:
    run = MonitoringRun.skipped(Trigger.SCHEDULED, DUE, SkipReason.OVERLAP)

    assert run.status is RunStatus.SKIPPED
    assert run.skip_reason is SkipReason.OVERLAP
    assert (run.started_at, run.finished_at, run.sources, run.lists, run.failure_kind) == (None, None, (), (), None)
    assert not run.counts_as_completed


def test_a_skipped_run_cannot_be_started_or_finished() -> None:
    skipped = MonitoringRun.skipped(Trigger.SCHEDULED, DUE, SkipReason.OVERLAP)

    with pytest.raises(ValueError, match="cannot start"):
        skipped.started(STARTED)
    with pytest.raises(ValueError, match="cannot finish"):
        skipped.finish(FINISHED)


def test_a_run_cannot_start_twice() -> None:
    with pytest.raises(ValueError, match="cannot start"):
        running().started(FINISHED)


def test_a_finished_run_cannot_finish_again() -> None:
    finished = running().finish(FINISHED, (done(),))

    with pytest.raises(ValueError, match="cannot finish"):
        finished.finish(FINISHED, (done(),))


def test_instants_must_be_aware() -> None:
    with pytest.raises(ValueError, match="naive datetime"):
        MonitoringRun.due(Trigger.SCHEDULED, datetime(2026, 12, 27, 11, 0))
    with pytest.raises(ValueError, match="naive datetime"):
        MonitoringRun.due(Trigger.SCHEDULED, DUE).started(datetime(2026, 12, 27, 11, 0))


def test_a_run_with_every_source_and_list_fine_is_completed() -> None:
    finished = running().finish(FINISHED, (done("Kabum"), done("Pichau")), (replanned(),))

    assert finished.status is RunStatus.COMPLETED
    assert finished.finished_at == FINISHED
    assert finished.counts_as_completed


def test_a_run_with_nothing_to_watch_is_completed() -> None:
    assert running().finish(FINISHED).status is RunStatus.COMPLETED


def test_a_failed_source_next_to_a_completed_one_is_partially_failed() -> None:
    finished = running().finish(FINISHED, (broken(), done("Kabum"), done("Pichau"), done("Mercado Livre")))

    assert finished.status is RunStatus.PARTIALLY_FAILED
    assert finished.counts_as_completed
    assert len(finished.sources) == 4


def test_every_source_failed_is_failed() -> None:
    finished = running().finish(FINISHED, (broken("Terabyte"), broken("Kabum")))

    assert finished.status is RunStatus.FAILED
    assert not finished.counts_as_completed


def test_a_run_whose_collection_could_not_run_is_failed() -> None:
    finished = running().finish(FINISHED, failure_kind="unexpected", failure_detail="X while collecting")

    assert (finished.status, finished.failure_kind) == (RunStatus.FAILED, "unexpected")


def test_a_failed_stage_after_a_completed_source_is_partially_failed() -> None:
    finished = running().finish(FINISHED, (done(),), failure_kind="unexpected", failure_detail="X while identifying")

    assert finished.status is RunStatus.PARTIALLY_FAILED


@pytest.mark.parametrize(
    "result", [ListResult.failed(uuid7(), "A", "planning_failed"), ListResult.not_run(uuid7(), "A")]
)
def test_a_list_that_was_not_replanned_makes_the_run_partially_failed(result: ListResult) -> None:
    finished = running().finish(FINISHED, (done(),), (replanned("B"), result))

    assert finished.status is RunStatus.PARTIALLY_FAILED


def test_interrupted_finishes_a_started_run_as_failed() -> None:
    finished = running().interrupted(FINISHED)

    assert finished.status is RunStatus.FAILED
    assert finished.failure_kind == FAILURE_INTERRUPTED
    assert (finished.started_at, finished.finished_at) == (STARTED, FINISHED)
    assert not finished.counts_as_completed


def test_interrupted_also_closes_a_run_that_never_got_its_start_time() -> None:
    finished = MonitoringRun.due(Trigger.CATCH_UP, DUE).interrupted(FINISHED)

    assert (finished.status, finished.started_at, finished.finished_at) == (RunStatus.FAILED, FINISHED, FINISHED)


def test_a_skipped_run_cannot_be_interrupted() -> None:
    with pytest.raises(ValueError, match="cannot"):
        MonitoringRun.skipped(Trigger.SCHEDULED, DUE, SkipReason.OVERLAP).interrupted(FINISHED)


@pytest.mark.parametrize(
    "build",
    [
        lambda: MonitoringRun(MonitoringRunId.new(), Trigger.SCHEDULED, RunStatus.SKIPPED, DUE),
        lambda: MonitoringRun(
            MonitoringRunId.new(),
            Trigger.SCHEDULED,
            RunStatus.SKIPPED,
            DUE,
            started_at=STARTED,
            skip_reason=SkipReason.OVERLAP,
        ),
        lambda: MonitoringRun(
            MonitoringRunId.new(),
            Trigger.SCHEDULED,
            RunStatus.SKIPPED,
            DUE,
            skip_reason=SkipReason.OVERLAP,
            sources=(done(),),
        ),
        lambda: MonitoringRun(MonitoringRunId.new(), Trigger.SCHEDULED, RunStatus.RUNNING, DUE, finished_at=FINISHED),
        lambda: MonitoringRun(MonitoringRunId.new(), Trigger.SCHEDULED, RunStatus.RUNNING, DUE, sources=(done(),)),
        lambda: MonitoringRun(
            MonitoringRunId.new(), Trigger.SCHEDULED, RunStatus.RUNNING, DUE, skip_reason=SkipReason.OVERLAP
        ),
        lambda: MonitoringRun(MonitoringRunId.new(), Trigger.SCHEDULED, RunStatus.COMPLETED, DUE),
        lambda: MonitoringRun(MonitoringRunId.new(), Trigger.SCHEDULED, RunStatus.COMPLETED, DUE, started_at=STARTED),
        lambda: MonitoringRun(
            MonitoringRunId.new(),
            Trigger.SCHEDULED,
            RunStatus.COMPLETED,
            DUE,
            started_at=STARTED,
            finished_at=FINISHED,
            skip_reason=SkipReason.OVERLAP,
        ),
    ],
)
def test_a_run_that_breaks_an_invariant_cannot_be_built(build: Callable[[], MonitoringRun]) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - each case has its own message
        build()


def test_a_source_result_has_a_failure_kind_if_and_only_if_it_failed() -> None:
    with pytest.raises(ValueError, match="failure kind"):
        SourceResult("Kabum", SourceStatus.FAILED)
    with pytest.raises(ValueError, match="failure kind"):
        SourceResult("Kabum", SourceStatus.COMPLETED, failure_kind="timeout")


def test_a_list_result_carries_a_plan_only_when_replanned() -> None:
    plan_id, list_id = uuid7(), uuid7()
    result = ListResult.replanned(list_id, "Upgrade", plan_id, Money.of("12.34"), is_complete=False)

    assert (result.outcome, result.buy_plan_id, result.real_total, result.is_complete) == (
        ListOutcome.REPLANNED,
        plan_id,
        Money.of("12.34"),
        False,
    )
    with pytest.raises(ValueError, match="replanned"):
        ListResult(list_id, "Upgrade", ListOutcome.REPLANNED)
    with pytest.raises(ValueError, match="replanned"):
        ListResult(list_id, "Upgrade", ListOutcome.NOT_RUN, plan_id, Money.of("1.00"), True)


def test_a_list_result_has_a_failure_kind_if_and_only_if_it_failed() -> None:
    failed = ListResult.failed(uuid7(), "A", "missing_shipping_fees", "no fee")

    assert (failed.outcome, failed.failure_kind, failed.failure_detail) == (
        ListOutcome.FAILED,
        "missing_shipping_fees",
        "no fee",
    )
    with pytest.raises(ValueError, match="failure kind"):
        ListResult(uuid7(), "A", ListOutcome.FAILED)
    with pytest.raises(ValueError, match="failure kind"):
        ListResult(uuid7(), "A", ListOutcome.NOT_RUN, failure_kind="x")


def test_the_statuses_have_their_stored_names() -> None:
    assert [status.value for status in RunStatus] == ["running", "completed", "partially_failed", "failed", "skipped"]
