from typing import Any
from uuid import UUID

from sqlalchemy import Connection, Engine, Row, insert, select

from cava.core.planning.domain.shopping_list import Line, LineRejection, ShoppingList, ShoppingListId, UsefulExtra
from cava.core.planning.domain.values import PlanningMode, ProductId, Quantity
from cava.core.planning.infrastructure.persistence.tables import (
    shopping_list_lines,
    shopping_list_useful_extras,
    shopping_lists,
)
from cava.core.shared_kernel.stored_values import (
    instant_to_text,
    optional_date_to_text,
    text_to_instant,
    text_to_optional_date,
)


class SqliteShoppingListRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, shopping_list: ShoppingList) -> None:
        shopping_list_id = str(shopping_list.shopping_list_id.value)
        with self._engine.begin() as connection:
            connection.execute(
                insert(shopping_lists).values(
                    id=shopping_list_id,
                    name=shopping_list.name,
                    mode=shopping_list.mode.value,
                    created_at=instant_to_text(shopping_list.created_at),
                    deadline=optional_date_to_text(shopping_list.deadline),
                )
            )
            connection.execute(
                insert(shopping_list_lines),
                [
                    {
                        "shopping_list_id": shopping_list_id,
                        "line_number": line.line_number,
                        "label": line.label,
                        "quantity": line.quantity.units,
                        "accepted_product_ids": [product_id.value for product_id in line.accepted_products],
                        "used_allowed": line.used_allowed,
                        "refs": list(line.refs),
                        "extra_units_cap": line.extra_units_cap,
                        "rejection": None if line.rejection is None else line.rejection.value,
                    }
                    for line in shopping_list.lines
                ],
            )
            useful_extra_rows = [
                {
                    "shopping_list_id": shopping_list_id,
                    "extra_number": extra_number,
                    "label": useful_extra.label,
                    "accepted_product_ids": [product_id.value for product_id in useful_extra.accepted_products],
                }
                for extra_number, useful_extra in enumerate(shopping_list.useful_extras, start=1)
            ]
            if useful_extra_rows:  # SQLAlchemy rejects an executemany without parameters
                connection.execute(insert(shopping_list_useful_extras), useful_extra_rows)

    def get(self, shopping_list_id: ShoppingListId) -> ShoppingList | None:
        with self._engine.connect() as connection:
            list_row = connection.execute(
                select(shopping_lists).where(shopping_lists.c.id == str(shopping_list_id.value))
            ).one_or_none()
            if list_row is None:
                return None
            return _load_shopping_list(connection, list_row)

    def list_all(self) -> tuple[ShoppingList, ...]:
        with self._engine.connect() as connection:
            list_rows = connection.execute(
                select(shopping_lists).order_by(shopping_lists.c.created_at.desc(), shopping_lists.c.id.desc())
            ).all()
            return tuple(_load_shopping_list(connection, list_row) for list_row in list_rows)


def _load_shopping_list(connection: Connection, list_row: Row[Any]) -> ShoppingList:
    return ShoppingList(
        shopping_list_id=ShoppingListId(UUID(list_row.id)),
        name=list_row.name,
        mode=PlanningMode(list_row.mode),
        lines=_load_lines(connection, list_row.id),
        created_at=text_to_instant(list_row.created_at),
        useful_extras=_load_useful_extras(connection, list_row.id),
        deadline=text_to_optional_date(list_row.deadline),
    )


def _load_lines(connection: Connection, shopping_list_id: str) -> tuple[Line, ...]:
    line_rows = connection.execute(
        select(shopping_list_lines)
        .where(shopping_list_lines.c.shopping_list_id == shopping_list_id)
        .order_by(shopping_list_lines.c.line_number)
    )
    return tuple(_line_from(line_row) for line_row in line_rows)


def _load_useful_extras(connection: Connection, shopping_list_id: str) -> tuple[UsefulExtra, ...]:
    extra_rows = connection.execute(
        select(shopping_list_useful_extras)
        .where(shopping_list_useful_extras.c.shopping_list_id == shopping_list_id)
        .order_by(shopping_list_useful_extras.c.extra_number)
    )
    return tuple(
        UsefulExtra(
            label=extra_row.label,
            accepted_products=tuple(ProductId(product_id) for product_id in extra_row.accepted_product_ids),
        )
        for extra_row in extra_rows
    )


def _line_from(line_row: Row[Any]) -> Line:
    return Line(
        line_number=line_row.line_number,
        label=line_row.label,
        quantity=Quantity(line_row.quantity),
        accepted_products=tuple(ProductId(product_id) for product_id in line_row.accepted_product_ids),
        used_allowed=line_row.used_allowed,
        refs=tuple(line_row.refs),
        extra_units_cap=line_row.extra_units_cap,
        rejection=None if line_row.rejection is None else LineRejection(line_row.rejection),
    )
