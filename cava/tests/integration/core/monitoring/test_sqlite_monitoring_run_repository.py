import threading
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid7

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from cava.app.database import create_database_engine, upgrade_database
from cava.core.monitoring.domain.monitoring_run import (
    ListResult,
    MonitoringRun,
    MonitoringRunId,
    RunStatus,
    SkipReason,
    SourceResult,
    SourceStatus,
)
from cava.core.monitoring.domain.schedule import Trigger
from cava.core.monitoring.infrastructure.persistence.sqlite_monitoring_run_repository import (
    SqliteMonitoringRunRepository,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from tests.monitoring_world import completed_source, failed_source, sao_paulo


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return engine


@pytest.fixture
def repository(engine: Engine) -> SqliteMonitoringRunRepository:
    return SqliteMonitoringRunRepository(engine)


def started(day: int, hour: int, run_id: MonitoringRunId | None = None) -> MonitoringRun:
    due = MonitoringRun.due(Trigger.SCHEDULED, sao_paulo(day, hour), run_id)
    return due.started(sao_paulo(day, hour, 0, 5))


def results() -> tuple[tuple[SourceResult, ...], tuple[ListResult, ...]]:
    sources = (
        SourceResult("Terabyte", SourceStatus.FAILED, failure_kind="timeout", failure_detail="slow", health="failing"),
        SourceResult("Kabum", SourceStatus.COMPLETED, 5, 1, 2, 3, health="healthy"),
    )
    lists = (
        ListResult.replanned(uuid7(), "Upgrade", uuid7(), Money.of("1234.56"), is_complete=False),
        ListResult.failed(uuid7(), "Office", "missing_shipping_fees", "no shipping fee for: Kabum"),
        ListResult.not_run(uuid7(), "Zeta"),
    )
    return sources, lists


def run_sql(engine: Engine, statement: str, **parameters: object) -> None:
    with engine.begin() as connection:
        connection.execute(text(statement), parameters)


def test_a_running_run_is_read_back_unchanged(repository: SqliteMonitoringRunRepository) -> None:
    run = started(27, 11)

    repository.add(run)

    assert repository.get(run.run_id) == run


def test_a_skipped_run_is_read_back_unchanged(repository: SqliteMonitoringRunRepository) -> None:
    skipped = MonitoringRun.skipped(Trigger.CATCH_UP, sao_paulo(27, 17), SkipReason.OVERLAP)

    repository.add(skipped)

    assert repository.get(skipped.run_id) == skipped


def test_a_finished_run_comes_back_with_its_source_and_list_results(repository: SqliteMonitoringRunRepository) -> None:
    run = started(27, 11)
    repository.add(run)
    sources, lists = results()
    finished = run.finish(sao_paulo(27, 11, 40), sources, lists)

    repository.save(finished)
    loaded = repository.get(run.run_id)

    assert loaded is not None
    assert (loaded.status, loaded.finished_at, loaded.started_at, loaded.due_at) == (
        RunStatus.PARTIALLY_FAILED,
        sao_paulo(27, 11, 40),
        sao_paulo(27, 11, 0, 5),
        sao_paulo(27, 11),
    )
    assert {result.source: result for result in loaded.sources} == {result.source: result for result in sources}
    assert {result.shopping_list_id: result for result in loaded.lists} == {
        result.shopping_list_id: result for result in lists
    }
    assert [result.source for result in loaded.sources] == ["Kabum", "Terabyte"]
    assert [result.name for result in loaded.lists] == ["Office", "Upgrade", "Zeta"]
    [replanned] = (result for result in loaded.lists if result.name == "Upgrade")
    assert (replanned.real_total, replanned.is_complete) == (Money.of("1234.56"), False)


def test_a_failed_run_keeps_its_failure_kind_and_detail(repository: SqliteMonitoringRunRepository) -> None:
    run = started(27, 11)
    repository.add(run)
    finished = run.finish(sao_paulo(27, 11, 5), failure_kind="unexpected", failure_detail="OSError while collecting")

    repository.save(finished)

    assert repository.get(run.run_id) == finished


def test_instants_are_stored_as_utc_text_and_read_back_in_sao_paulo(
    engine: Engine, repository: SqliteMonitoringRunRepository
) -> None:
    run = started(27, 11)
    repository.add(run)

    with engine.connect() as connection:
        due_text, started_text = connection.execute(text("SELECT due_at, started_at FROM monitoring_runs")).one()

    assert due_text == datetime(2026, 12, 27, 14, 0, tzinfo=UTC).isoformat()
    assert started_text == datetime(2026, 12, 27, 14, 0, 5, tzinfo=UTC).isoformat()
    loaded = repository.get(run.run_id)
    assert loaded is not None
    assert loaded.due_at.tzinfo is BUSINESS_TIME_ZONE
    assert loaded.due_at.utcoffset() is not None
    assert loaded.due_at == sao_paulo(27, 11)


def test_an_unknown_run_is_none(repository: SqliteMonitoringRunRepository) -> None:
    assert repository.get(MonitoringRunId.new()) is None


def test_recent_runs_are_newest_due_first_then_by_id_and_limited(repository: SqliteMonitoringRunRepository) -> None:
    low, high = sorted((MonitoringRunId.new(), MonitoringRunId.new()), key=lambda each: each.value)
    early, tied_low, tied_high = started(27, 8), started(27, 11, low), started(27, 11, high)
    skipped = MonitoringRun.skipped(Trigger.SCHEDULED, sao_paulo(27, 14), SkipReason.OVERLAP)
    for run in (tied_low, early, skipped, tied_high):
        repository.add(run)

    assert [run.run_id for run in repository.list_recent(10)] == [skipped.run_id, high, low, early.run_id]
    assert [run.run_id for run in repository.list_recent(2)] == [skipped.run_id, high]
    assert repository.list_recent(10)[0].status is RunStatus.SKIPPED


def test_the_order_is_by_instant_and_not_by_the_text_of_the_time_zone_offset(
    repository: SqliteMonitoringRunRepository,
) -> None:
    morning, evening = started(27, 8), started(27, 20)
    for run in (evening, morning):
        repository.add(run)

    assert [run.due_at for run in repository.list_recent(10)] == [sao_paulo(27, 20), sao_paulo(27, 8)]


def test_an_empty_history_has_nothing_recent_running_due_or_completed(
    repository: SqliteMonitoringRunRepository,
) -> None:
    assert repository.list_recent(5) == ()
    assert repository.running() == ()
    assert repository.latest_due_at() is None
    assert repository.latest_completed() is None


def test_running_lists_only_runs_that_have_not_finished_oldest_first(repository: SqliteMonitoringRunRepository) -> None:
    first, second, done = started(27, 8), started(27, 11), started(27, 14)
    for run in (second, done, first):
        repository.add(run)
    repository.save(done.finish(sao_paulo(27, 15)))
    repository.add(MonitoringRun.skipped(Trigger.SCHEDULED, sao_paulo(27, 17), SkipReason.OVERLAP))

    assert [run.run_id for run in repository.running()] == [first.run_id, second.run_id]


def test_the_latest_due_time_counts_skipped_runs(repository: SqliteMonitoringRunRepository) -> None:
    repository.add(started(27, 11))
    repository.add(MonitoringRun.skipped(Trigger.SCHEDULED, sao_paulo(27, 17), SkipReason.OVERLAP))

    assert repository.latest_due_at() == sao_paulo(27, 17)


def test_the_latest_completed_run_is_the_last_started_completed_or_partially_failed_one(
    repository: SqliteMonitoringRunRepository,
) -> None:
    completed, partial, failed, running = started(27, 8), started(27, 11), started(27, 14), started(27, 17)
    for run in (completed, partial, failed, running):
        repository.add(run)
    repository.save(completed.finish(sao_paulo(27, 9), (completed_source(),)))
    repository.save(partial.finish(sao_paulo(27, 12), (completed_source(), failed_source())))
    repository.save(failed.finish(sao_paulo(27, 15), (failed_source(),)))
    repository.add(MonitoringRun.skipped(Trigger.SCHEDULED, sao_paulo(27, 20), SkipReason.OVERLAP))

    latest = repository.latest_completed()

    assert latest is not None
    assert (latest.run_id, latest.status) == (partial.run_id, RunStatus.PARTIALLY_FAILED)
    assert len(latest.sources) == 2


def test_a_finished_run_cannot_be_added(repository: SqliteMonitoringRunRepository) -> None:
    with pytest.raises(ValueError, match="only a running or skipped"):
        repository.add(started(27, 11).finish(sao_paulo(27, 12)))


def test_a_run_cannot_be_added_twice(repository: SqliteMonitoringRunRepository) -> None:
    run = started(27, 11)
    repository.add(run)

    with pytest.raises(IntegrityError):
        repository.add(run)


def test_a_running_run_can_be_finished_once_and_finishing_twice_raises(
    repository: SqliteMonitoringRunRepository,
) -> None:
    run = started(27, 11)
    repository.add(run)
    finished = run.finish(sao_paulo(27, 12), (completed_source(),))

    repository.save(finished)

    with pytest.raises(ValueError, match="cannot be saved"):
        repository.save(finished)
    with pytest.raises(ValueError, match="cannot be saved"):
        repository.save(run.finish(sao_paulo(27, 13), (failed_source(),)))
    assert repository.get(run.run_id) == finished


def test_a_run_that_was_never_added_or_was_skipped_cannot_be_saved(repository: SqliteMonitoringRunRepository) -> None:
    with pytest.raises(ValueError, match="not stored"):
        repository.save(started(27, 11).finish(sao_paulo(27, 12)))
    skipped = MonitoringRun.skipped(Trigger.SCHEDULED, sao_paulo(27, 17), SkipReason.OVERLAP)
    repository.add(skipped)
    with pytest.raises(ValueError, match="skipped"):
        repository.save(started(27, 17, skipped.run_id).finish(sao_paulo(27, 18)))
    assert repository.get(skipped.run_id) == skipped


def test_finishing_is_one_transaction_so_a_bad_child_leaves_the_run_running(
    engine: Engine, repository: SqliteMonitoringRunRepository
) -> None:
    run = started(27, 11)
    repository.add(run)
    twice = run.finish(sao_paulo(27, 12), (completed_source("Kabum"), completed_source("Kabum")))

    with pytest.raises(IntegrityError):
        repository.save(twice)

    assert repository.get(run.run_id) == run
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM monitoring_run_sources")).scalar_one() == 0


def test_the_repository_has_no_way_to_delete() -> None:
    names = {name for name in dir(SqliteMonitoringRunRepository) if not name.startswith("_")}

    assert names == {"add", "save", "get", "list_recent", "running", "latest_due_at", "latest_completed"}


def test_the_history_survives_a_new_engine(tmp_path: Path) -> None:
    path = tmp_path / "again.db"
    first = create_database_engine(path)
    upgrade_database(first)
    run = started(27, 11)
    sources, lists = results()
    SqliteMonitoringRunRepository(first).add(run)
    SqliteMonitoringRunRepository(first).save(run.finish(sao_paulo(27, 12), sources, lists))
    first.dispose()

    second = create_database_engine(path)
    loaded = SqliteMonitoringRunRepository(second).get(run.run_id)
    second.dispose()

    assert loaded is not None
    assert (loaded.status, len(loaded.sources), len(loaded.lists)) == (RunStatus.PARTIALLY_FAILED, 2, 3)


@pytest.fixture
def finished_run(repository: SqliteMonitoringRunRepository) -> MonitoringRun:
    run = started(27, 11)
    repository.add(run)
    sources, lists = results()
    finished = run.finish(sao_paulo(27, 12), sources, lists)
    repository.save(finished)
    return finished


@pytest.mark.parametrize("table", ["monitoring_runs", "monitoring_run_sources", "monitoring_run_lists"])
def test_the_database_rejects_deleting_from_any_history_table(
    engine: Engine, finished_run: MonitoringRun, table: str
) -> None:
    with pytest.raises(DBAPIError, match="never deleted"):
        run_sql(engine, f"DELETE FROM {table}")

    with engine.connect() as connection:
        assert connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() >= 1


@pytest.mark.parametrize("table", ["monitoring_runs", "monitoring_run_sources", "monitoring_run_lists"])
def test_the_database_rejects_deleting_even_while_the_run_is_running(
    engine: Engine, repository: SqliteMonitoringRunRepository, table: str
) -> None:
    run = started(27, 11)
    repository.add(run)
    run_sql(
        engine,
        "INSERT INTO monitoring_run_sources VALUES (:id, 'Pichau', 'completed', 1, 0, 0, 0, NULL, NULL, NULL)",
        id=str(run.run_id.value),
    )
    run_sql(
        engine,
        "INSERT INTO monitoring_run_lists VALUES (:id, 'x', 'Upgrade', 'not_run', NULL, NULL, NULL, NULL, NULL)",
        id=str(run.run_id.value),
    )

    with pytest.raises(DBAPIError, match="never deleted"):
        run_sql(engine, f"DELETE FROM {table}")


def test_the_database_rejects_replacing_a_run_row(engine: Engine, finished_run: MonitoringRun) -> None:
    with pytest.raises(DBAPIError, match="never deleted"):
        run_sql(
            engine,
            "INSERT OR REPLACE INTO monitoring_runs (id, trigger, status, due_at) "
            "VALUES (:id, 'manual', 'running', :at)",
            id=str(finished_run.run_id.value),
            at="2026-12-27T15:00:00+00:00",
        )


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE monitoring_runs SET status = 'running'",
        "UPDATE monitoring_runs SET failure_kind = 'tampered'",
        "UPDATE monitoring_run_sources SET snapshots = 999",
        "UPDATE monitoring_run_lists SET real_total = '0.01'",
    ],
)
def test_the_database_rejects_changing_a_finished_run_or_its_children(
    engine: Engine, finished_run: MonitoringRun, statement: str
) -> None:
    with pytest.raises(DBAPIError, match="never changes"):
        run_sql(engine, statement)


def test_the_database_rejects_adding_children_to_a_finished_run(engine: Engine, finished_run: MonitoringRun) -> None:
    with pytest.raises(DBAPIError, match="never changes"):
        run_sql(
            engine,
            "INSERT INTO monitoring_run_sources VALUES (:id, 'Pichau', 'completed', 1, 0, 0, 0, NULL, NULL, NULL)",
            id=str(finished_run.run_id.value),
        )
    with pytest.raises(DBAPIError, match="never changes"):
        run_sql(
            engine,
            "INSERT INTO monitoring_run_lists VALUES (:id, 'x', 'Late', 'not_run', NULL, NULL, NULL, NULL, NULL)",
            id=str(finished_run.run_id.value),
        )


def test_the_database_rejects_changing_a_skipped_run(engine: Engine, repository: SqliteMonitoringRunRepository) -> None:
    repository.add(MonitoringRun.skipped(Trigger.SCHEDULED, sao_paulo(27, 17), SkipReason.OVERLAP))

    with pytest.raises(DBAPIError, match="never changes"):
        run_sql(engine, "UPDATE monitoring_runs SET status = 'running'")


def test_a_running_run_can_still_be_changed_and_given_children(
    engine: Engine, repository: SqliteMonitoringRunRepository
) -> None:
    run = started(27, 11)
    repository.add(run)

    run_sql(engine, "UPDATE monitoring_runs SET failure_kind = 'x' WHERE id = :id", id=str(run.run_id.value))
    run_sql(
        engine,
        "INSERT INTO monitoring_run_sources VALUES (:id, 'Pichau', 'completed', 1, 0, 0, 0, NULL, NULL, NULL)",
        id=str(run.run_id.value),
    )


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO monitoring_runs (id, trigger, status, due_at) VALUES ('a', 'whenever', 'running', 'x')",
        "INSERT INTO monitoring_runs (id, trigger, status, due_at) VALUES ('a', 'manual', 'paused', 'x')",
    ],
)
def test_the_database_checks_the_trigger_and_status_values(engine: Engine, statement: str) -> None:
    with pytest.raises(IntegrityError):
        run_sql(engine, statement)


def test_children_must_belong_to_a_stored_run(engine: Engine) -> None:
    with pytest.raises(DBAPIError):
        run_sql(
            engine,
            "INSERT INTO monitoring_run_sources VALUES ('nobody', 'Pichau', 'completed', 1, 0, 0, 0, NULL, NULL, NULL)",
        )


def test_the_repository_works_from_threads_other_than_the_one_that_made_the_engine(
    repository: SqliteMonitoringRunRepository,
) -> None:
    """The ticker, the worker of a run and the main thread share one engine (D13)."""
    run = started(27, 11)
    repository.add(run)
    sources, lists = results()
    finished = run.finish(sao_paulo(27, 12), sources, lists)
    skipped = MonitoringRun.skipped(Trigger.SCHEDULED, sao_paulo(27, 17), SkipReason.OVERLAP)
    errors: list[BaseException] = []
    seen: dict[str, object] = {}

    def worker() -> None:
        try:
            repository.save(finished)
            seen["worker"] = repository.get(run.run_id)
        except BaseException as error:
            errors.append(error)

    def ticker() -> None:
        try:
            repository.add(skipped)
            seen["latest_due_at"] = repository.latest_due_at()
            seen["running"] = repository.running()
            seen["recent"] = repository.list_recent(10)
            seen["latest_completed"] = repository.latest_completed()
        except BaseException as error:
            errors.append(error)

    for target in (worker, ticker):
        thread = threading.Thread(target=target)
        thread.start()
        thread.join(timeout=30)
        assert not thread.is_alive()

    assert errors == []
    assert seen["worker"] == repository.get(run.run_id)
    assert seen["latest_due_at"] == sao_paulo(27, 17)
    assert seen["running"] == ()
    assert [each.run_id for each in repository.list_recent(10)] == [skipped.run_id, run.run_id]
    latest = seen["latest_completed"]
    assert isinstance(latest, MonitoringRun)
    assert latest.run_id == run.run_id


def test_a_run_added_on_one_thread_is_read_on_another_with_connections_held_open(
    engine: Engine,
) -> None:
    """A connection pooled by one thread is checked out by another; SQLite must not refuse it."""
    repository = SqliteMonitoringRunRepository(engine)
    runs = [started(27, hour) for hour in (8, 11, 14)]
    errors: list[BaseException] = []

    def add(run: MonitoringRun) -> None:
        try:
            repository.add(run)
        except BaseException as error:
            errors.append(error)

    for run in runs:
        thread = threading.Thread(target=add, args=(run,))
        thread.start()
        thread.join(timeout=30)
    read = repository.list_recent(10)

    assert errors == []
    assert [run.run_id for run in read] == [run.run_id for run in reversed(runs)]
