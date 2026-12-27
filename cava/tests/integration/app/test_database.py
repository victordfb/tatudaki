from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect, text

from cava.app.database import create_database_engine, upgrade_database
from cava.core.planning.infrastructure.persistence.tables import planning_metadata

PLANNING_TABLES = {
    "shopping_lists",
    "shopping_list_lines",
    "shopping_list_useful_extras",
    "buy_plans",
    "unfulfillable_lines",
    "source_orders",
    "planned_items",
    "order_extras",
    "order_coupons",
    "optimistic_order_coupons",
    "order_cashback",
    "optimistic_order_cashback",
}


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    return create_database_engine(tmp_path / "cava.db")


def applied_revisions(engine: Engine) -> list[str]:
    with engine.connect() as connection:
        return list(connection.execute(text("SELECT version_num FROM alembic_version")).scalars())


def test_upgrade_creates_the_planning_tables_and_records_the_revision(engine: Engine) -> None:
    upgrade_database(engine)

    assert set(inspect(engine).get_table_names()) == PLANNING_TABLES | {"alembic_version"}
    assert applied_revisions(engine) == ["planning_0008"]


def test_upgrading_an_up_to_date_database_changes_nothing(engine: Engine) -> None:
    upgrade_database(engine)

    upgrade_database(engine)

    assert set(inspect(engine).get_table_names()) == PLANNING_TABLES | {"alembic_version"}
    assert applied_revisions(engine) == ["planning_0008"]


def test_the_table_definitions_match_the_migrated_schema(engine: Engine) -> None:
    upgrade_database(engine)

    with engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), planning_metadata)

    assert differences == []


def test_every_connection_enforces_foreign_keys(engine: Engine) -> None:
    with engine.connect() as connection:
        assert connection.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
