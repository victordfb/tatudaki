import uuid
from typing import Any

from sqlalchemy import Engine, Row, insert, select

from cava.core.purchasing.domain.purchase_list import PurchaseList, PurchaseListOrigin, PurchaseListStatus
from cava.core.purchasing.infrastructure.persistence.tables import purchase_lists
from cava.core.shared_kernel.stored_values import (
    instant_to_text,
    optional_instant_to_text,
    text_to_instant,
    text_to_optional_instant,
)


class SqlitePurchaseListRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, purchase_list: PurchaseList) -> None:
        with self._engine.begin() as connection:
            connection.execute(insert(purchase_lists).values(_row_of(purchase_list)))

    def get(self, shopping_list_id: uuid.UUID) -> PurchaseList | None:
        with self._engine.connect() as connection:
            row = connection.execute(
                select(purchase_lists).where(purchase_lists.c.shopping_list_id == str(shopping_list_id))
            ).one_or_none()
            return None if row is None else _list_from(row)

    def save(self, purchase_list: PurchaseList) -> None:
        values = _row_of(purchase_list)
        with self._engine.begin() as connection:
            updated = connection.execute(
                purchase_lists.update()
                .where(purchase_lists.c.shopping_list_id == values["shopping_list_id"])
                .values(values)
            )
            if updated.rowcount != 1:
                raise ValueError(f"purchase list {values['shopping_list_id']} was never added")

    def list_open(self) -> tuple[PurchaseList, ...]:
        return self._all(purchase_lists.c.status == PurchaseListStatus.TO_BUY.value)

    def list_all(self) -> tuple[PurchaseList, ...]:
        return self._all(None)

    def _all(self, condition: Any) -> tuple[PurchaseList, ...]:
        query = select(purchase_lists).order_by(purchase_lists.c.marked_at, purchase_lists.c.shopping_list_id)
        if condition is not None:
            query = query.where(condition)
        with self._engine.connect() as connection:
            return tuple(_list_from(row) for row in connection.execute(query))


def _row_of(purchase_list: PurchaseList) -> dict[str, Any]:
    return {
        "shopping_list_id": str(purchase_list.shopping_list_id),
        "status": purchase_list.status.value,
        "origin": purchase_list.origin.value,
        "marked_at": instant_to_text(purchase_list.marked_at),
        "marked_by": purchase_list.marked_by,
        "frozen_at": optional_instant_to_text(purchase_list.frozen_at),
        "dismissed_at": optional_instant_to_text(purchase_list.dismissed_at),
        "dismissed_by": purchase_list.dismissed_by,
        "dismissal_reason": purchase_list.dismissal_reason,
    }


def _list_from(row: Row[Any]) -> PurchaseList:
    return PurchaseList(
        shopping_list_id=uuid.UUID(row.shopping_list_id),
        status=PurchaseListStatus(row.status),
        origin=PurchaseListOrigin(row.origin),
        marked_at=text_to_instant(row.marked_at),
        marked_by=row.marked_by,
        frozen_at=text_to_optional_instant(row.frozen_at),
        dismissed_at=text_to_optional_instant(row.dismissed_at),
        dismissed_by=row.dismissed_by,
        dismissal_reason=row.dismissal_reason,
    )
