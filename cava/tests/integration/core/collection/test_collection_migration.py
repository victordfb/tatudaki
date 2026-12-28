import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError

import cava.app.database as database
from cava.app.database import MIGRATION_VERSION_LOCATIONS, create_database_engine, upgrade_database
from cava.core.collection.domain.collection_run import CollectionRun
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.observation import ObservedListing
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import SourceId
from cava.core.collection.domain.source_health import SourceHealth
from cava.core.collection.infrastructure.persistence.sqlite_collection_run_repository import (
    SqliteCollectionRunRepository,
)
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.collection.infrastructure.persistence.sqlite_source_health_repository import (
    SqliteSourceHealthRepository,
)
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId
from cava.core.planning.domain.values import PlanningMode
from cava.core.planning.infrastructure.persistence.sqlite_shopping_list_repository import SqliteShoppingListRepository
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

COLLECTION_TABLES = {"sellers", "listings", "collection_runs", "price_snapshots", "source_health"}
NOW = datetime(2026, 12, 27, 11, 0, tzinfo=UTC)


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


def a_stored_shopping_list(engine: Engine) -> ShoppingList:
    created = ShoppingList.create(
        ShoppingListId.new(), "Upgrade", PlanningMode.PURCHASE, [LineDraft("Fan", 2, ("fan",), False, ())], NOW
    )
    assert isinstance(created, Ok)
    SqliteShoppingListRepository(engine).add(created.value)
    return created.value


def store_a_price(engine: Engine) -> None:
    source_id = SourceId("kabum")
    run = CollectionRun.start(source_id, NOW)
    seller, price = Seller("kabum", "Kabum"), Money.of("10.00")
    url = "https://kabum.example/1"
    observation = ObservedListing(source_id, "1", seller, url, "Fan", Condition.NEW, price, None, None, NOW)
    listing = Listing.first_seen(observation)
    SqliteCollectionRunRepository(engine).add(run)
    SqliteListingRepository(engine).record(listing, PriceSnapshot.of(observation, listing.listing_id, run.run_id))


def test_a_database_from_before_the_collection_branch_gains_its_tables(engine: Engine) -> None:
    migrate(engine, "planning_0010")
    shopping_list = a_stored_shopping_list(engine)
    assert not COLLECTION_TABLES & set(inspect(engine).get_table_names())

    upgrade_database(engine)

    assert set(inspect(engine).get_table_names()) >= COLLECTION_TABLES
    assert SqliteShoppingListRepository(engine).get(shopping_list.shopping_list_id) == shopping_list


def test_downgrading_the_collection_branch_leaves_the_planning_data_intact(engine: Engine) -> None:
    upgrade_database(engine)
    shopping_list = a_stored_shopping_list(engine)
    store_a_price(engine)

    migrate(engine, "collection@base", down=True)

    assert not COLLECTION_TABLES & set(inspect(engine).get_table_names())
    assert SqliteShoppingListRepository(engine).get(shopping_list.shopping_list_id) == shopping_list
    with engine.connect() as connection:
        remaining = set(connection.execute(text("SELECT version_num FROM alembic_version")).scalars())
    assert remaining == {
        "planning_0012",
        "identification_0002",
        "monitoring_0002",
        "discounts_0002",
        "cashback_0001",
        "purchasing_0001",
        "alerts_0001",
        "watchlists_0001",
    }

    upgrade_database(engine)

    store_a_price(engine)


def rows_of(engine: Engine) -> dict[str, list[tuple[object, ...]]]:
    """Everything in the tables that exist since `collection_0001`."""
    with engine.connect() as connection:
        return {
            table: [tuple(row) for row in connection.execute(text(f"SELECT * FROM {table}"))]
            for table in sorted(COLLECTION_TABLES - {"source_health"})
        }


def assert_snapshots_are_protected(engine: Engine) -> None:
    for statement in ("UPDATE price_snapshots SET suspect = 1", "DELETE FROM price_snapshots"):
        with pytest.raises(IntegrityError, match="append-only"), engine.begin() as connection:
            connection.execute(text(statement))


def test_the_health_table_is_added_and_removed_without_touching_the_collected_data(engine: Engine) -> None:
    migrate(engine, "planning_0008")
    migrate(engine, "collection_0001")
    store_a_price(engine)
    before = rows_of(engine)
    tables = set(inspect(engine).get_table_names())
    assert all(before.values())
    assert "source_health" not in tables

    migrate(engine, "collection_0002")

    assert set(inspect(engine).get_table_names()) == tables | {"source_health"}
    assert rows_of(engine) == before
    assert_snapshots_are_protected(engine)
    assert SqliteSourceHealthRepository(engine).list_all() == ()  # earlier runs give no health

    run = CollectionRun.start(SourceId("kabum"), NOW).read_succeeded().finish(NOW)
    SqliteCollectionRunRepository(engine).add(run)
    health = SourceHealth.after(run, 1, None)
    assert health is not None
    SqliteSourceHealthRepository(engine).save(health)
    before = rows_of(engine)

    migrate(engine, "collection_0001", down=True)

    assert set(inspect(engine).get_table_names()) == tables
    assert rows_of(engine) == before
    assert_snapshots_are_protected(engine)
