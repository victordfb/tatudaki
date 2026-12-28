from typing import Any
from uuid import UUID

from sqlalchemy import Engine, Row, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from cava.core.shared_kernel.stored_values import instant_to_text, money_to_text, text_to_instant, text_to_money
from cava.core.watchlists.domain.list_reference import ListReference, ReferenceKind
from cava.core.watchlists.infrastructure.persistence.tables import list_references


class SqliteListReferenceRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(self, shopping_list_id: UUID) -> ListReference | None:
        with self._engine.connect() as connection:
            row = connection.execute(
                select(list_references).where(list_references.c.shopping_list_id == str(shopping_list_id))
            ).one_or_none()
        return None if row is None else _reference_of(row)

    def save(self, reference: ListReference) -> None:
        values = {
            "shopping_list_id": str(reference.shopping_list_id),
            "reference_total": money_to_text(reference.total),
            "kind": reference.kind.value,
            "set_at": instant_to_text(reference.set_at),
            "source_plan_id": str(reference.source_plan_id),
        }
        with self._engine.begin() as connection:
            connection.execute(
                sqlite_insert(list_references)
                .values(values)
                .on_conflict_do_update(index_elements=[list_references.c.shopping_list_id], set_=values)
            )

    def list_all(self) -> tuple[ListReference, ...]:
        with self._engine.connect() as connection:
            rows = connection.execute(select(list_references).order_by(list_references.c.shopping_list_id)).all()
        return tuple(_reference_of(row) for row in rows)


def _reference_of(row: Row[Any]) -> ListReference:
    return ListReference(
        shopping_list_id=UUID(row.shopping_list_id),
        total=text_to_money(row.reference_total),
        kind=ReferenceKind(row.kind),
        set_at=text_to_instant(row.set_at),
        source_plan_id=UUID(row.source_plan_id),
    )
