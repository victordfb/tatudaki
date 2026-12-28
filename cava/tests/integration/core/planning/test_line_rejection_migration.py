import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect, text

import cava.app.database as database
from cava.app.database import MIGRATION_VERSION_LOCATIONS, create_database_engine, upgrade_database
from cava.core.planning.domain.shopping_list import (
    LineDraft,
    LineRejection,
    ShoppingList,
    ShoppingListId,
    UsefulExtraDraft,
)
from cava.core.planning.domain.values import PlanningMode, ProductId
from cava.core.planning.infrastructure.persistence.sqlite_shopping_list_repository import SqliteShoppingListRepository
from cava.core.shared_kernel.result import Ok
from cava.core.shared_kernel.stored_values import instant_to_text

BEFORE, WITH_REJECTION = "planning_0009", "planning_0010"
NOW = datetime(2026, 12, 20, 17, 0, tzinfo=UTC)
NEW_COLUMN = "rejection"
FILLED_TABLES = {"shopping_lists", "shopping_list_lines", "shopping_list_useful_extras"}


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    return create_database_engine(tmp_path / "cava.db")


def migrate(engine: Engine, revision: str, *, down: bool = False) -> None:
    config = Config()
    config.set_main_option("script_location", str(Path(database.__file__).parent / "migrations"))
    config.set_main_option("path_separator", "os")
    config.set_main_option("version_locations", os.pathsep.join(MIGRATION_VERSION_LOCATIONS))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        (command.downgrade if down else command.upgrade)(config, revision)


def columns_of(engine: Engine) -> dict[str, set[str]]:
    inspector = inspect(engine)
    return {
        table: {column["name"] for column in inspector.get_columns(table)}
        for table in inspector.get_table_names()
        if table != "alembic_version"
    }


def rows_without_the_new_column(engine: Engine) -> dict[str, list[dict[str, Any]]]:
    with engine.connect() as connection:
        return {
            table: [
                {column: value for column, value in row.items() if column != NEW_COLUMN}
                for row in connection.execute(text(f"SELECT * FROM {table}")).mappings()
            ]
            for table in columns_of(engine)
        }


def test_a_line_saved_before_the_migration_loads_without_a_rejection_and_every_row_stays(engine: Engine) -> None:
    migrate(engine, BEFORE)
    shopping_list_id = ShoppingListId.new()
    values = {"list": str(shopping_list_id.value), "at": instant_to_text(NOW), "products": json.dumps(["fan"])}
    with engine.begin() as connection:
        for statement in (
            "INSERT INTO shopping_lists (id, name, mode, created_at) VALUES (:list, 'Antiga', 'purchase', :at)",
            "INSERT INTO shopping_list_lines "
            "(shopping_list_id, line_number, label, quantity, accepted_product_ids, used_allowed, refs) "
            "VALUES (:list, 1, 'Fan', 2, :products, 0, '[]')",
        ):
            connection.execute(text(statement), values)
    rows, columns = rows_without_the_new_column(engine), columns_of(engine)

    migrate(engine, WITH_REJECTION)

    assert rows_without_the_new_column(engine) == rows
    assert columns_of(engine) == {**columns, "shopping_list_lines": columns["shopping_list_lines"] | {NEW_COLUMN}}
    loaded = SqliteShoppingListRepository(engine).get(shopping_list_id)
    assert loaded is not None
    assert (loaded.lines[0].accepted_products, loaded.lines[0].rejection) == ((ProductId("fan"),), None)


def test_downgrading_drops_only_the_rejection_and_keeps_every_line_and_useful_extra(engine: Engine) -> None:
    upgrade_database(engine)
    created = ShoppingList.create(
        ShoppingListId.new(),
        "Upgrade",
        PlanningMode.PURCHASE,
        [
            LineDraft("Fan", 2, ("fan",), False, ("pc-1",)),
            LineDraft("GPU", 1, (), False, ("pc-2",), rejection=LineRejection.IDENTIFIER_CONFLICT),
        ],
        NOW,
        useful_extras=[UsefulExtraDraft("Pasta", ("pasta",))],
    )
    assert isinstance(created, Ok)
    SqliteShoppingListRepository(engine).add(created.value)
    migrate(engine, WITH_REJECTION, down=True)
    rows, columns = rows_without_the_new_column(engine), columns_of(engine)
    assert {table for table, table_rows in rows.items() if table_rows} == FILLED_TABLES

    migrate(engine, BEFORE, down=True)

    assert rows_without_the_new_column(engine) == rows
    assert columns_of(engine) == {**columns, "shopping_list_lines": columns["shopping_list_lines"] - {NEW_COLUMN}}
