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
    migrate(engine, "discounts_0002")

    assert tables_of(engine) == DISCOUNTS_TABLES | {"alembic_version"}
    with engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), discounts_metadata) == []


def test_the_indexes_exist(engine: Engine) -> None:
    migrate(engine, "discounts_0002")

    assert {index["name"] for index in inspect(engine).get_indexes("coupons")} == {"ix_coupons_source_code"}
    assert {index["name"] for index in inspect(engine).get_indexes("coupon_events")} == {"ix_coupon_events_coupon_id"}


def test_downgrade_drops_both_tables_and_the_eligible_products(engine: Engine) -> None:
    upgrade_database(engine)
    before = tables_of(engine) - DISCOUNTS_TABLES

    migrate(engine, "discounts@base", down=True)

    assert tables_of(engine) == before
    assert not {"discounts_0001", "discounts_0002"} & revisions_of(engine)


def test_upgrade_reaches_the_discounts_head_together_with_the_other_branches(engine: Engine) -> None:
    upgrade_database(engine)

    assert "discounts_0002" in revisions_of(engine)
    assert "discounts_0001" not in revisions_of(engine)
    assert {"planning_0011", "collection_0003", "identification_0002", "monitoring_0001"} <= revisions_of(engine)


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


SEEN_COLUMNS = {"origin", "first_seen_at", "last_seen_at"}


def columns_of(engine: Engine) -> set[str]:
    return {column["name"] for column in inspect(engine).get_columns("coupons")}


def insert_a_manual_coupon(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO coupons (id, source, code, provenance, discount_kind, percent, multi_use,"
                " eligibility_known, verification, added_at) VALUES ('00000000-0000-0000-0000-000000000001', 'Kabum',"
                " 'TATU10', 'manual', 'percent', '10', 0, 1, 'unverified', '2026-12-20T13:00:00+00:00')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO coupon_events (coupon_id, kind, at, recorded_by) VALUES"
                " ('00000000-0000-0000-0000-000000000001', 'added', '2026-12-20T13:00:00+00:00', 'victor')"
            )
        )


def test_0002_is_a_revision_on_the_discounts_branch_after_0001() -> None:
    from cava.core.discounts.infrastructure.persistence.migrations import discounts_0002_coupon_sightings as migration

    assert migration.revision == "discounts_0002"
    assert migration.down_revision == "discounts_0001"
    assert migration.branch_labels is None


def test_0002_adds_three_nullable_columns_and_matches_the_table_definitions(engine: Engine) -> None:
    migrate(engine, "discounts_0001")
    assert not SEEN_COLUMNS & columns_of(engine)

    migrate(engine, "discounts_0002")

    assert columns_of(engine) >= SEEN_COLUMNS
    assert all(
        column["nullable"] for column in inspect(engine).get_columns("coupons") if column["name"] in SEEN_COLUMNS
    )
    with engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), discounts_metadata) == []


def test_upgrading_from_0001_keeps_a_manual_coupon_and_loads_it_with_the_new_fields_empty(engine: Engine) -> None:
    from cava.core.discounts.infrastructure.persistence.sqlite_coupon_repository import SqliteCouponRepository

    migrate(engine, "discounts_0001")
    insert_a_manual_coupon(engine)

    migrate(engine, "discounts_0002")

    [coupon] = SqliteCouponRepository(engine).list_all()
    assert (coupon.source, coupon.code.value) == ("Kabum", "TATU10")
    assert (coupon.origin, coupon.first_seen_at, coupon.last_seen_at) == (None, None, None)
    events = SqliteCouponRepository(engine).events_of([coupon.coupon_id])[coupon.coupon_id]
    assert [event.kind.value for event in events] == ["added"]


def test_downgrading_to_0001_removes_the_columns_and_keeps_the_coupon_and_its_history(engine: Engine) -> None:
    migrate(engine, "discounts_0002")
    insert_a_manual_coupon(engine)

    migrate(engine, "discounts_0001", down=True)

    assert not SEEN_COLUMNS & columns_of(engine)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT code FROM coupons")).scalars().all() == ["TATU10"]
        assert connection.execute(text("SELECT kind FROM coupon_events")).scalars().all() == ["added"]
    assert "discounts_0001" in revisions_of(engine)
    assert {"ix_coupons_source_code"} == {index["name"] for index in inspect(engine).get_indexes("coupons")}
