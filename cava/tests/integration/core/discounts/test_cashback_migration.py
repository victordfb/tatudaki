import os
from pathlib import Path, PurePath

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect, text

import cava.app.database as database
from cava.app.database import MIGRATION_VERSION_LOCATIONS, create_database_engine, upgrade_database
from cava.core.discounts.infrastructure.persistence.cashback_tables import cashback_metadata

CASHBACK_TABLES = {"cashback_rules", "cashback_providers", "cashback_provider_changes"}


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


def tables_of(engine: Engine) -> set[str]:
    return set(inspect(engine).get_table_names())


def revisions_of(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        return set(connection.execute(text("SELECT version_num FROM alembic_version")).scalars())


def test_the_branch_alone_creates_the_three_tables_and_matches_the_table_definitions(engine: Engine) -> None:
    migrate(engine, "cashback_0001")

    assert tables_of(engine) == CASHBACK_TABLES | {"alembic_version"}
    assert revisions_of(engine) == {"cashback_0001"}
    with engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), cashback_metadata) == []


def test_the_unique_current_index_is_partial(engine: Engine) -> None:
    migrate(engine, "cashback_0001")

    [index] = [i for i in inspect(engine).get_indexes("cashback_rules") if i["name"] == "uq_cashback_rules_current"]
    assert index["unique"] == 1
    assert index["column_names"] == ["source", "provider_key"]
    with engine.connect() as connection:
        sql = connection.execute(
            text("SELECT sql FROM sqlite_master WHERE name = 'uq_cashback_rules_current'")
        ).scalar_one()
    assert "WHERE ended_at IS NULL" in sql


def test_downgrade_drops_the_three_tables_and_leaves_the_other_branches_alone(engine: Engine) -> None:
    upgrade_database(engine)
    before = tables_of(engine) - CASHBACK_TABLES
    other_heads = revisions_of(engine) - {"cashback_0001"}

    migrate(engine, "cashback@base", down=True)

    assert tables_of(engine) == before
    assert revisions_of(engine) == other_heads
    assert "cashback_0001" not in revisions_of(engine)


def test_the_branch_comes_back_after_a_downgrade(engine: Engine) -> None:
    upgrade_database(engine)
    migrate(engine, "cashback@base", down=True)

    upgrade_database(engine)

    assert tables_of(engine) >= CASHBACK_TABLES
    assert "cashback_0001" in revisions_of(engine)


def test_the_coupon_branch_downgrade_does_not_touch_the_cashback_tables(engine: Engine) -> None:
    upgrade_database(engine)

    migrate(engine, "discounts@base", down=True)

    assert tables_of(engine) >= CASHBACK_TABLES
    assert "cashback_0001" in revisions_of(engine)
    assert "coupons" not in tables_of(engine)


def test_the_migration_is_its_own_branch_with_no_parent() -> None:
    from cava.core.discounts.infrastructure.persistence.migrations import (
        cashback_0001_create_cashback_rules as migration,
    )

    assert migration.revision == "cashback_0001"
    assert migration.down_revision is None
    assert migration.branch_labels == ("cashback",)


def test_the_discounts_migrations_folder_is_registered() -> None:
    expected = ("discounts", "infrastructure", "persistence", "migrations")
    assert any(PurePath(location).parts[-len(expected) :] == expected for location in MIGRATION_VERSION_LOCATIONS)
