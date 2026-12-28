from uuid import UUID, uuid7

import pytest

from cava.core.monitoring.application.commands.execute_monitoring_run import ExecuteMonitoringRun, UnknownMonitoringRun
from cava.core.monitoring.application.handlers.execute_monitoring_run_handler import ExecuteMonitoringRunHandler
from cava.core.monitoring.application.ports.run_stages import CollectionRejected
from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView
from cava.core.monitoring.domain.monitoring_run import (
    ListResult,
    MonitoringRun,
    MonitoringRunId,
    RunStatus,
    SkipReason,
    SourceResult,
)
from cava.core.monitoring.domain.schedule import Trigger
from cava.core.monitoring.infrastructure.in_memory import InMemoryMonitoringRunRepository
from cava.core.monitoring.infrastructure.threading_run_gate import ThreadingRunGate
from cava.core.shared_kernel.clock import FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from tests.monitoring_world import (
    CallLog,
    FakeCollection,
    FakeIdentification,
    FakeReplanner,
    FakeScope,
    RecordingListener,
    TextsByProduct,
    a_saved_list,
    completed_source,
    every_source,
    failed_source,
    sao_paulo,
)


class Fixture:
    def __init__(self, scope: FakeScope | None = None, texts: TextsByProduct | None = None) -> None:
        self.log = CallLog()
        self.clock = FakeClock(sao_paulo(27, 11, 40))
        self.runs = InMemoryMonitoringRunRepository()
        self.gate = ThreadingRunGate()
        self.scope = scope or FakeScope()
        self.texts = texts or TextsByProduct()
        self.collection = FakeCollection(self.log)
        self.identification = FakeIdentification(self.log)
        self.replanner = FakeReplanner(self.log)
        self.listener = RecordingListener()
        self.handler = ExecuteMonitoringRunHandler(
            self.runs,
            self.gate,
            self.scope,
            self.texts,
            self.collection,
            self.identification,
            self.replanner,
            self.listener,
            self.clock,
        )

    def start_run(self) -> UUID:
        """What the starter leaves behind: a running run and a held gate."""
        run = MonitoringRun.due(Trigger.SCHEDULED, sao_paulo(27, 11)).started(sao_paulo(27, 11, 0, 20))
        self.runs.add(run)
        assert self.gate.try_acquire()
        return run.run_id.value

    def execute(self) -> MonitoringRunView:
        result = self.handler.handle(ExecuteMonitoringRun(self.start_run()))
        assert isinstance(result, Ok), result
        return result.value


def sources_of(view: MonitoringRunView) -> list[tuple[str, str, str | None]]:
    return [(source.source, source.status, source.failure_kind) for source in view.sources]


def test_a_unknown_run_is_an_error_and_releases_nothing() -> None:
    fixture = Fixture()
    assert fixture.gate.try_acquire()
    unknown = uuid7()

    assert fixture.handler.handle(ExecuteMonitoringRun(unknown)) == Err(UnknownMonitoringRun(unknown))
    assert UnknownMonitoringRun(unknown).message == f"unknown monitoring run: {unknown}"
    assert fixture.gate.try_acquire() is False


@pytest.mark.parametrize("finished", [False, True])
def test_a_run_that_is_not_running_is_returned_untouched_and_the_gate_stays_with_its_owner(finished: bool) -> None:
    fixture = Fixture(FakeScope(watched=(uuid7(),)))
    run = MonitoringRun.skipped(Trigger.SCHEDULED, sao_paulo(27, 17), SkipReason.OVERLAP)
    if finished:
        started = MonitoringRun.due(Trigger.SCHEDULED, sao_paulo(27, 14)).started(sao_paulo(27, 14))
        fixture.runs.add(started)
        run = started.finish(sao_paulo(27, 15))
        fixture.runs.save(run)
    else:
        fixture.runs.add(run)
    assert fixture.gate.try_acquire()

    result = fixture.handler.handle(ExecuteMonitoringRun(run.run_id.value))

    assert isinstance(result, Ok)
    assert result.value.status == run.status.value
    assert fixture.log.calls == []
    assert fixture.gate.try_acquire() is False
    assert fixture.runs.get(run.run_id) == run
    assert fixture.listener.told == []


def test_the_scope_is_the_distinct_products_of_the_watch_the_saved_lists_and_the_purchase_lists() -> None:
    a, b, c, d, e = (uuid7() for _ in range(5))
    saved = a_saved_list("Upgrade", b, c, d)  # c is also watched
    fixture = Fixture(FakeScope(watched=(a, c), saved=(saved,), purchase=(e, a)))

    view = fixture.execute()

    assert fixture.texts.requested == [(a, c, b, d, e)]
    assert len(fixture.collection.searched[0]) == 5
    assert view.status == "completed"


def test_a_product_that_is_in_no_scope_is_not_searched() -> None:
    watched, unrelated = uuid7(), uuid7()
    fixture = Fixture(FakeScope(watched=(watched,)), TextsByProduct({watched: "AMD 7600", unrelated: "Intel 14900"}))

    fixture.execute()

    assert fixture.collection.searched == [("AMD 7600",)]


def test_search_texts_are_stripped_deduplicated_ignoring_case_and_blanks_are_dropped() -> None:
    one, two, three, four = uuid7(), uuid7(), uuid7(), uuid7()
    texts = TextsByProduct({one: " AMD 7600 ", two: "amd 7600", three: "   ", four: "Intel 14900"})
    fixture = Fixture(FakeScope(watched=(one, two, three, four)), texts)

    fixture.execute()

    assert fixture.collection.searched == [("AMD 7600", "Intel 14900")]


def test_with_no_scope_at_all_the_run_completes_calling_neither_collection_nor_re_optimization() -> None:
    fixture = Fixture()

    view = fixture.execute()

    assert (view.status, view.sources, view.lists, view.failure_kind) == ("completed", (), (), None)
    assert fixture.log.calls == []
    assert fixture.gate.try_acquire() is True


def test_scenario_one_a_source_that_times_out_leaves_the_other_three_collected() -> None:
    fixture = Fixture(FakeScope(watched=(uuid7(),)))
    fixture.collection.answer = Ok(every_source(failing=["Terabyte"]))

    view = fixture.execute()

    assert view.status == "partially_failed"
    assert sources_of(view) == [
        ("Kabum", "completed", None),
        ("Pichau", "completed", None),
        ("Terabyte", "failed", "timeout"),
        ("Mercado Livre", "completed", None),
    ]
    assert [source.snapshots for source in view.sources] == [2, 2, 0, 2]


def test_every_source_failed_fails_the_run_and_re_optimizes_nothing() -> None:
    fixture = Fixture(FakeScope(watched=(uuid7(),), saved=(a_saved_list("Upgrade", uuid7()),)))
    fixture.collection.answer = Ok(every_source(failing=["Kabum", "Pichau", "Terabyte", "Mercado Livre"]))

    view = fixture.execute()

    assert view.status == "failed"
    assert len(view.sources) == 4
    assert fixture.log.calls == ["collect"]
    assert fixture.replanner.replanned == []
    assert view.lists == ()


def test_everything_fine_is_completed_and_every_list_is_re_optimized_oldest_first() -> None:
    first, second = a_saved_list("First", uuid7()), a_saved_list("Second", uuid7())
    fixture = Fixture(FakeScope(saved=(first, second)))

    view = fixture.execute()

    assert view.status == "completed"
    assert [(result.name, result.outcome, result.is_complete) for result in view.lists] == [
        ("First", "replanned", True),
        ("Second", "replanned", True),
    ]
    assert [result.real_total for result in view.lists] == [Money.of("10.00")] * 2
    assert all(result.buy_plan_id is not None for result in view.lists)


def test_the_stages_run_one_after_the_other_and_never_at_once() -> None:
    first, second = a_saved_list("First", uuid7()), a_saved_list("Second", uuid7())
    fixture = Fixture(FakeScope(watched=(uuid7(),), saved=(first, second)))

    fixture.execute()

    assert fixture.log.calls == ["collect", "identify", "replan First", "replan Second"]
    assert fixture.log.most_at_once == 1


def test_the_gate_is_released_when_the_run_ends() -> None:
    fixture = Fixture(FakeScope(watched=(uuid7(),)))

    fixture.execute()

    assert fixture.gate.try_acquire() is True


def test_the_finished_run_is_stored_once_and_told_to_the_listener() -> None:
    fixture = Fixture(FakeScope(watched=(uuid7(),)))

    view = fixture.execute()

    stored = fixture.runs.get(MonitoringRunId(view.run_id))
    assert stored is not None
    assert (stored.status, stored.finished_at) == (RunStatus.COMPLETED, sao_paulo(27, 11, 40))
    assert fixture.listener.told == [view]


def test_a_listener_that_raises_never_changes_the_run() -> None:
    fixture = Fixture(FakeScope(watched=(uuid7(),)))
    fixture.listener.error = RuntimeError("alert channel down")

    view = fixture.execute()

    assert view.status == "completed"
    assert fixture.gate.try_acquire() is True


def test_one_list_that_fails_does_not_stop_the_next_and_the_run_is_partially_failed() -> None:
    first, second = a_saved_list("First", uuid7()), a_saved_list("Second", uuid7())
    fixture = Fixture(FakeScope(watched=(uuid7(),), saved=(first, second)))
    fixture.replanner.answers[first.shopping_list_id] = ListResult.failed(
        first.shopping_list_id, "First", "missing_shipping_fees", "no fee for Kabum"
    )

    view = fixture.execute()

    assert view.status == "partially_failed"
    assert [(result.name, result.outcome, result.failure_kind) for result in view.lists] == [
        ("First", "failed", "missing_shipping_fees"),
        ("Second", "replanned", None),
    ]
    assert [saved.name for saved in fixture.replanner.replanned] == ["First", "Second"]


def test_a_replanner_that_raises_fails_that_list_only_and_hides_the_message() -> None:
    first, second = a_saved_list("First", uuid7()), a_saved_list("Second", uuid7())
    fixture = Fixture(FakeScope(watched=(uuid7(),), saved=(first, second)))
    fixture.replanner.answers[first.shopping_list_id] = RuntimeError("password=hunter2")

    view = fixture.execute()

    assert view.status == "partially_failed"
    failed, replanned = view.lists
    assert (failed.outcome, failed.failure_kind, failed.failure_detail) == (
        "failed",
        "unexpected",
        "RuntimeError while re-optimizing",
    )
    assert replanned.outcome == "replanned"
    assert fixture.gate.try_acquire() is True


def test_an_identification_that_raises_leaves_the_lists_not_run_and_the_run_partially_failed() -> None:
    saved = a_saved_list("Upgrade", uuid7())
    fixture = Fixture(FakeScope(watched=(uuid7(),), saved=(saved,)))
    fixture.identification.error = ValueError("secret detail")

    view = fixture.execute()

    assert view.status == "partially_failed"
    assert (view.failure_kind, view.failure_detail) == ("unexpected", "ValueError while identifying")
    assert [(result.name, result.outcome) for result in view.lists] == [("Upgrade", "not_run")]
    assert fixture.replanner.replanned == []
    assert len(view.sources) == 4
    assert fixture.gate.try_acquire() is True


def test_a_collection_that_raises_fails_the_run_and_stops_the_pipeline() -> None:
    fixture = Fixture(FakeScope(watched=(uuid7(),), saved=(a_saved_list("Upgrade", uuid7()),)))
    fixture.collection.answer = RuntimeError("browser crashed: secret")

    view = fixture.execute()

    assert (view.status, view.failure_kind, view.failure_detail) == (
        "failed",
        "unexpected",
        "RuntimeError while collecting",
    )
    assert fixture.log.calls == ["collect"]
    assert fixture.gate.try_acquire() is True


def test_a_scope_that_raises_fails_the_run_while_collecting() -> None:
    fixture = Fixture()

    class BrokenScope(FakeScope):
        def watched_product_ids(self) -> tuple[UUID, ...]:
            raise OSError("disk")

    fixture.handler = ExecuteMonitoringRunHandler(
        fixture.runs,
        fixture.gate,
        BrokenScope(),
        fixture.texts,
        fixture.collection,
        fixture.identification,
        fixture.replanner,
        fixture.listener,
        fixture.clock,
    )

    view = fixture.execute()

    assert (view.status, view.failure_detail) == ("failed", "OSError while collecting")


def test_a_rejected_collection_request_fails_the_run_with_the_problems() -> None:
    fixture = Fixture(FakeScope(watched=(uuid7(),)))
    fixture.collection.answer = Err(CollectionRejected(("a search text is blank", "unknown source x")))

    view = fixture.execute()

    assert (view.status, view.failure_kind) == ("failed", "invalid_request")
    assert view.failure_detail == "a search text is blank; unknown source x"
    assert fixture.log.calls == ["collect"]


def test_a_failed_save_still_releases_the_gate() -> None:
    fixture = Fixture(FakeScope(watched=(uuid7(),)))
    run_id = fixture.start_run()

    class BrokenSave(InMemoryMonitoringRunRepository):
        def save(self, run: MonitoringRun) -> None:
            raise RuntimeError("database is down")

    broken = BrokenSave()
    stored = fixture.runs.get(MonitoringRunId(run_id))
    assert stored is not None
    broken.add(stored)
    handler = ExecuteMonitoringRunHandler(
        broken,
        fixture.gate,
        fixture.scope,
        fixture.texts,
        fixture.collection,
        fixture.identification,
        fixture.replanner,
        fixture.listener,
        fixture.clock,
    )

    with pytest.raises(RuntimeError, match="database is down"):
        handler.handle(ExecuteMonitoringRun(run_id))

    assert fixture.gate.try_acquire() is True


def test_sources_and_lists_are_kept_in_the_order_the_stages_gave_them() -> None:
    saved = a_saved_list("Upgrade", uuid7())
    fixture = Fixture(FakeScope(watched=(uuid7(),), saved=(saved,)))
    results: tuple[SourceResult, ...] = (completed_source("Pichau"), failed_source("Kabum", "unreachable"))
    fixture.collection.answer = Ok(results)

    view = fixture.execute()

    assert [source.source for source in view.sources] == ["Pichau", "Kabum"]
    assert view.status == "partially_failed"
