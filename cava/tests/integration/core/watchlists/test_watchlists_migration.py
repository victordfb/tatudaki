import os
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError

import cava.app.database as database
from cava.app.database import MIGRATION_VERSION_LOCATIONS, create_database_engine, upgrade_database
from cava.core.shared_kernel.money import Money
from cava.core.watchlists.domain.watchlist_item import WatchlistItem
from cava.core.watchlists.infrastructure.persistence.sqlite_watchlist_repository import SqliteWatchlistRepository
from cava.core.watchlists.infrastructure.persistence.tables import watchlists_metadata
from tests.monitoring_world import sao_paulo
from tests.watchlists_world import RTX

WATCHLISTS_TABLES = {"watchlist_items", "list_references"}
INSERT_REFERENCE = "INSERT INTO list_references VALUES ('list', '10000.00', :kind, '2026-12-28T11:00:00+00:00', 'plan')"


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


def test_the_watchlists_branch_is_in_the_version_locations() -> None:
    assert any(
        Path(location).name == "migrations" and "watchlists" in Path(location).parts
        for location in MIGRATION_VERSION_LOCATIONS
    )


def test_the_branch_alone_creates_and_drops_its_two_tables_and_nothing_else(engine: Engine) -> None:
    migrate(engine, "watchlists@head")

    assert tables_of(engine) == WATCHLISTS_TABLES | {"alembic_version"}
    assert revisions_of(engine) == {"watchlists_0001"}

    migrate(engine, "watchlists@base", down=True)

    assert tables_of(engine) == {"alembic_version"}
    assert revisions_of(engine) == set()


def test_the_branch_is_independent_of_the_other_branches(engine: Engine) -> None:
    upgrade_database(engine)
    before = tables_of(engine)

    migrate(engine, "watchlists@base", down=True)

    assert tables_of(engine) == before - WATCHLISTS_TABLES
    assert "watchlists_0001" not in revisions_of(engine)
    assert {"planning_0011", "collection_0003", "monitoring_0002", "alerts_0001"} <= revisions_of(engine)

    upgrade_database(engine)

    assert tables_of(engine) >= WATCHLISTS_TABLES


def test_the_other_branches_can_be_removed_without_touching_the_watchlist(engine: Engine) -> None:
    upgrade_database(engine)
    repository = SqliteWatchlistRepository(engine)
    item = WatchlistItem(RTX, Money.of("3500.00"), sao_paulo(28, 8))
    assert repository.add(item)

    migrate(engine, "alerts@base", down=True)

    assert repository.get(RTX) == item


def test_the_stored_watchlist_is_lost_on_downgrade_and_upgrade_again_starts_empty(engine: Engine) -> None:
    upgrade_database(engine)
    SqliteWatchlistRepository(engine).add(WatchlistItem(RTX, None, sao_paulo(28, 8)))

    migrate(engine, "watchlists@base", down=True)
    upgrade_database(engine)

    assert SqliteWatchlistRepository(engine).list_all() == ()


def test_the_table_definitions_match_the_migrated_schema(engine: Engine) -> None:
    migrate(engine, "watchlists@head")

    with engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), watchlists_metadata)

    assert differences == []


def test_the_columns_and_keys_are_the_documented_ones(engine: Engine) -> None:
    upgrade_database(engine)
    inspector = inspect(engine)

    items = {c["name"]: c for c in inspector.get_columns("watchlist_items")}
    references = {c["name"]: c for c in inspector.get_columns("list_references")}

    assert list(items) == ["product_id", "target_price", "added_at"]
    assert (items["target_price"]["nullable"], items["added_at"]["nullable"]) == (True, False)
    assert inspector.get_pk_constraint("watchlist_items")["constrained_columns"] == ["product_id"]
    assert list(references) == ["shopping_list_id", "reference_total", "kind", "set_at", "source_plan_id"]
    assert not any(c["nullable"] for name, c in references.items() if name != "shopping_list_id" and c["nullable"])
    assert inspector.get_pk_constraint("list_references")["constrained_columns"] == ["shopping_list_id"]
    assert inspector.get_foreign_keys("watchlist_items") == []
    assert inspector.get_foreign_keys("list_references") == []


def test_one_item_per_product_is_enforced_by_the_database(engine: Engine) -> None:
    upgrade_database(engine)
    insert = "INSERT INTO watchlist_items VALUES ('p', NULL, '2026-12-28T11:00:00+00:00')"
    with engine.begin() as connection:
        connection.execute(text(insert))

    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text(insert))


@pytest.mark.parametrize("kind", ["first_plan", "alerted"])
def test_a_reference_kind_of_the_domain_is_accepted(engine: Engine, kind: str) -> None:
    upgrade_database(engine)

    with engine.begin() as connection:
        connection.execute(text(INSERT_REFERENCE), {"kind": kind})


def test_any_other_reference_kind_is_rejected(engine: Engine) -> None:
    upgrade_database(engine)

    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text(INSERT_REFERENCE), {"kind": "guessed"})
