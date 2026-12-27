from typing import Any
from uuid import UUID

from sqlalchemy import Engine, Row, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from cava.core.collection.domain.collection_run import CollectionRunId
from cava.core.collection.domain.connector_health import ConnectorHealth
from cava.core.collection.domain.source import SourceId
from cava.core.collection.domain.source_health import HealthReason, SourceHealth
from cava.core.collection.infrastructure.persistence.tables import source_health
from cava.core.shared_kernel.stored_values import (
    instant_to_text,
    optional_instant_to_text,
    text_to_instant,
    text_to_optional_instant,
)


class SqliteSourceHealthRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(self, source_id: SourceId) -> SourceHealth | None:
        with self._engine.connect() as connection:
            row = connection.execute(
                select(source_health).where(source_health.c.source_id == source_id.value)
            ).one_or_none()
            return None if row is None else _health_from(row)

    def save(self, health: SourceHealth) -> None:
        row = _row_of(health)
        with self._engine.begin() as connection:
            connection.execute(
                sqlite_insert(source_health)
                .values(row)
                .on_conflict_do_update(index_elements=[source_health.c.source_id], set_=row)
            )

    def list_all(self) -> tuple[SourceHealth, ...]:
        with self._engine.connect() as connection:
            rows = connection.execute(select(source_health).order_by(source_health.c.source_id))
            return tuple(_health_from(row) for row in rows)


def _row_of(health: SourceHealth) -> dict[str, Any]:
    return {
        "source_id": health.source_id.value,
        "health": health.health.value,
        "reason": None if health.reason is None else health.reason.value,
        "offers_are_stale": health.offers_are_stale,
        "since": instant_to_text(health.since),
        "checked_at": instant_to_text(health.checked_at),
        "last_run_id": str(health.last_run_id.value),
        "last_run_results": health.last_run_results,
        "last_healthy_at": optional_instant_to_text(health.last_healthy_at),
        "last_healthy_results": health.last_healthy_results,
    }


def _health_from(row: Row[Any]) -> SourceHealth:
    return SourceHealth(
        source_id=SourceId(row.source_id),
        health=ConnectorHealth(row.health),
        reason=None if row.reason is None else HealthReason(row.reason),
        offers_are_stale=row.offers_are_stale,
        since=text_to_instant(row.since),
        checked_at=text_to_instant(row.checked_at),
        last_run_id=CollectionRunId(UUID(row.last_run_id)),
        last_run_results=row.last_run_results,
        last_healthy_at=text_to_optional_instant(row.last_healthy_at),
        last_healthy_results=row.last_healthy_results,
    )
