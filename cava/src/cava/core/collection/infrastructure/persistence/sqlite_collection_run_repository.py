from typing import Any
from uuid import UUID

from sqlalchemy import Engine, Row, insert, select, update

from cava.core.collection.domain.collection_run import CollectionRun, CollectionRunId, RunStatus
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.persistence.tables import collection_runs
from cava.core.shared_kernel.stored_values import (
    instant_to_text,
    optional_instant_to_text,
    text_to_instant,
    text_to_optional_instant,
)


class SqliteCollectionRunRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, run: CollectionRun) -> None:
        with self._engine.begin() as connection:
            connection.execute(insert(collection_runs).values(_row_of(run)))

    def save(self, run: CollectionRun) -> None:
        row = _row_of(run)
        with self._engine.begin() as connection:
            updated = connection.execute(update(collection_runs).where(collection_runs.c.id == row["id"]).values(row))
            if updated.rowcount != 1:
                raise ValueError(f"run {run.run_id.value} was never added")

    def get(self, run_id: CollectionRunId) -> CollectionRun | None:
        with self._engine.connect() as connection:
            row = connection.execute(
                select(collection_runs).where(collection_runs.c.id == str(run_id.value))
            ).one_or_none()
            return None if row is None else _run_from(row)


def _row_of(run: CollectionRun) -> dict[str, Any]:
    return {
        "id": str(run.run_id.value),
        "source_id": run.source_id.value,
        "started_at": instant_to_text(run.started_at),
        "finished_at": optional_instant_to_text(run.finished_at),
        "status": run.status.value,
        "failed_reads": run.failed_reads,
        "failure_kind": None if run.failure is None else run.failure.kind.value,
        "failure_detail": None if run.failure is None else run.failure.detail,
    }


def _run_from(row: Row[Any]) -> CollectionRun:
    return CollectionRun(
        run_id=CollectionRunId(UUID(row.id)),
        source_id=SourceId(row.source_id),
        started_at=text_to_instant(row.started_at),
        status=RunStatus(row.status),
        failed_reads=row.failed_reads,
        failure=(
            None if row.failure_kind is None else ConnectorFailure(FailureKind(row.failure_kind), row.failure_detail)
        ),
        finished_at=text_to_optional_instant(row.finished_at),
    )
