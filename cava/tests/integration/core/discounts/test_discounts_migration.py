import os
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect, text

import cava.app.database as database
from cava.app.database import MIGRATION_VERSION_LOCATIONS, create_database_engine, upgrade_database
from cava.core.discounts.infrastructure.persistence.tables import discounts_metadata

DISCOUNTS_TABLES = {"coupons", "coupon_events", "coupon_eligible_products"}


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


def test_the_migration_creates_the_three_tables_and_matches_the_table_definitions(engine: Engine) -> None:
    migrate(engine, "discounts_0001")

    assert tables_of(engine) == DISCOUNTS_TABLES | {"alembic_version"}
    with engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), discounts_metadata) == []


def test_the_indexes_exist(engine: Engine) -> None:
    migrate(engine, "discounts_0001")

    assert {index["name"] for index in inspect(engine).get_indexes("coupons")} == {"ix_coupons_source_code"}
    assert {index["name"] for index in inspect(engine).get_indexes("coupon_events")} == {"ix_coupon_events_coupon_id"}


def test_downgrade_drops_both_tables_and_the_eligible_products(engine: Engine) -> None:
    upgrade_database(engine)
    before = tables_of(engine) - DISCOUNTS_TABLES

    migrate(engine, "discounts@base", down=True)

    assert tables_of(engine) == before
    assert "discounts_0001" not in revisions_of(engine)


def test_upgrade_reaches_the_discounts_head_together_with_the_other_branches(engine: Engine) -> None:
    upgrade_database(engine)

    assert "discounts_0001" in revisions_of(engine)
    assert {"planning_0010", "collection_0002", "identification_0002", "monitoring_0001"} <= revisions_of(engine)


def test_the_migration_is_its_own_branch_with_no_parent() -> None:
    from cava.core.discounts.infrastructure.persistence.migrations import discounts_0001_create_coupons as migration

    assert migration.down_revision is None
    assert migration.branch_labels == ("discounts",)


def test_the_check_constraints_refuse_unknown_values(engine: Engine) -> None:
    upgrade_database(engine)
    row = {
        "id": "1", "source": "Kabum", "code": "A", "provenance": "manual", "discount_kind": "free_shipping",
        "multi_use": 0, "eligibility_known": 1, "verification": "unverified", "added_at": "2026-12-20T13:00:00+00:00",
    }  # fmt: skip
    insert = (
        "INSERT INTO coupons (id, source, code, provenance, discount_kind, multi_use, eligibility_known, verification,"
        " added_at) VALUES (:id, :source, :code, :provenance, :discount_kind, :multi_use, :eligibility_known,"
        " :verification, :added_at)"
    )
    from sqlalchemy.exc import IntegrityError

    for column, bad in (("provenance", "bot"), ("discount_kind", "bogus"), ("verification", "maybe")):
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(text(insert), row | {column: bad})
    with engine.begin() as connection:
        connection.execute(text(insert), row)
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text("INSERT INTO coupon_events (coupon_id, kind, at, recorded_by) VALUES ('1', 'deleted', 'x', 'v')")
        )
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text("INSERT INTO coupon_events (coupon_id, kind, at, recorded_by) VALUES ('nope', 'added', 'x', 'v')")
        )
