from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, Engine, Row, insert, select, update

from cava.core.monitoring.domain.monitoring_run import (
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
from cava.core.monitoring.infrastructure.persistence.tables import (
    monitoring_run_lists,
    monitoring_run_sources,
    monitoring_runs,
)
from cava.core.shared_kernel.stored_values import (
    instant_to_text,
    money_to_text,
    optional_instant_to_text,
    text_to_instant,
    text_to_money,
    text_to_optional_instant,
)

_COMPLETED = (RunStatus.COMPLETED.value, RunStatus.PARTIALLY_FAILED.value)


class SqliteMonitoringRunRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, run: MonitoringRun) -> None:
        if run.status not in (RunStatus.RUNNING, RunStatus.SKIPPED):
            raise ValueError(
                f"only a running or skipped run is added, the run {run.run_id.value} is {run.status.value}"
            )
        with self._engine.begin() as connection:
            connection.execute(insert(monitoring_runs).values(**_run_values(run)))

    def save(self, run: MonitoringRun) -> None:
        run_id = str(run.run_id.value)
        with self._engine.begin() as connection:
            stored_status = connection.execute(
                select(monitoring_runs.c.status).where(monitoring_runs.c.id == run_id)
            ).scalar_one_or_none()
            if stored_status != RunStatus.RUNNING.value:
                raise ValueError(f"the run {run_id} cannot be saved: it is {stored_status or 'not stored'}")
            if run.sources:
                connection.execute(
                    insert(monitoring_run_sources),
                    [_source_values(run_id, source) for source in run.sources],
                )
            if run.lists:
                connection.execute(insert(monitoring_run_lists), [_list_values(run_id, result) for result in run.lists])
            values = _run_values(run)
            del values["id"]
            connection.execute(update(monitoring_runs).where(monitoring_runs.c.id == run_id).values(**values))

    def get(self, run_id: MonitoringRunId) -> MonitoringRun | None:
        with self._engine.connect() as connection:
            row = connection.execute(
                select(monitoring_runs).where(monitoring_runs.c.id == str(run_id.value))
            ).one_or_none()
            return None if row is None else _load_run(connection, row)

    def list_recent(self, limit: int) -> tuple[MonitoringRun, ...]:
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(monitoring_runs)
                .order_by(monitoring_runs.c.due_at.desc(), monitoring_runs.c.id.desc())
                .limit(limit)
            ).all()
            return tuple(_load_run(connection, row) for row in rows)

    def running(self) -> tuple[MonitoringRun, ...]:
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(monitoring_runs)
                .where(monitoring_runs.c.status == RunStatus.RUNNING.value)
                .order_by(monitoring_runs.c.due_at, monitoring_runs.c.id)
            ).all()
            return tuple(_load_run(connection, row) for row in rows)

    def latest_due_at(self) -> datetime | None:
        with self._engine.connect() as connection:
            rows = connection.execute(select(monitoring_runs.c.due_at)).scalars()
            return max((text_to_instant(text) for text in rows), default=None)

    def latest_completed(self) -> MonitoringRun | None:
        with self._engine.connect() as connection:
            rows = connection.execute(select(monitoring_runs).where(monitoring_runs.c.status.in_(_COMPLETED))).all()
            if not rows:
                return None
            latest = max(rows, key=lambda row: (text_to_instant(row.started_at), row.id))
            return _load_run(connection, latest)


def _run_values(run: MonitoringRun) -> dict[str, Any]:
    return {
        "id": str(run.run_id.value),
        "trigger": run.trigger.value,
        "status": run.status.value,
        "skip_reason": None if run.skip_reason is None else run.skip_reason.value,
        "due_at": instant_to_text(run.due_at),
        "started_at": optional_instant_to_text(run.started_at),
        "finished_at": optional_instant_to_text(run.finished_at),
        "failure_kind": run.failure_kind,
        "failure_detail": run.failure_detail,
    }


def _source_values(run_id: str, source: SourceResult) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "source": source.source,
        "status": source.status.value,
        "snapshots": source.snapshots,
        "suspect_snapshots": source.suspect_snapshots,
        "closed_listings": source.closed_listings,
        "failed_reads": source.failed_reads,
        "failure_kind": source.failure_kind,
        "failure_detail": source.failure_detail,
        "health": source.health,
    }


def _list_values(run_id: str, result: ListResult) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "shopping_list_id": str(result.shopping_list_id),
        "name": result.name,
        "outcome": result.outcome.value,
        "buy_plan_id": None if result.buy_plan_id is None else str(result.buy_plan_id),
        "real_total": None if result.real_total is None else money_to_text(result.real_total),
        "is_complete": result.is_complete,
        "failure_kind": result.failure_kind,
        "failure_detail": result.failure_detail,
    }


def _load_run(connection: Connection, row: Row[Any]) -> MonitoringRun:
    source_rows = connection.execute(
        select(monitoring_run_sources)
        .where(monitoring_run_sources.c.run_id == row.id)
        .order_by(monitoring_run_sources.c.source)
    )
    list_rows = connection.execute(
        select(monitoring_run_lists)
        .where(monitoring_run_lists.c.run_id == row.id)
        .order_by(monitoring_run_lists.c.name, monitoring_run_lists.c.shopping_list_id)
    )
    return MonitoringRun(
        run_id=MonitoringRunId(UUID(row.id)),
        trigger=Trigger(row.trigger),
        status=RunStatus(row.status),
        due_at=text_to_instant(row.due_at),
        started_at=text_to_optional_instant(row.started_at),
        finished_at=text_to_optional_instant(row.finished_at),
        skip_reason=None if row.skip_reason is None else SkipReason(row.skip_reason),
        failure_kind=row.failure_kind,
        failure_detail=row.failure_detail,
        sources=tuple(_source_from(source_row) for source_row in source_rows),
        lists=tuple(_list_from(list_row) for list_row in list_rows),
    )


def _source_from(row: Row[Any]) -> SourceResult:
    return SourceResult(
        source=row.source,
        status=SourceStatus(row.status),
        snapshots=row.snapshots,
        suspect_snapshots=row.suspect_snapshots,
        closed_listings=row.closed_listings,
        failed_reads=row.failed_reads,
        failure_kind=row.failure_kind,
        failure_detail=row.failure_detail,
        health=row.health,
    )


def _list_from(row: Row[Any]) -> ListResult:
    return ListResult(
        shopping_list_id=UUID(row.shopping_list_id),
        name=row.name,
        outcome=ListOutcome(row.outcome),
        buy_plan_id=None if row.buy_plan_id is None else UUID(row.buy_plan_id),
        real_total=None if row.real_total is None else text_to_money(row.real_total),
        is_complete=row.is_complete,
        failure_kind=row.failure_kind,
        failure_detail=row.failure_detail,
    )
