import os
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect, text

import cava.app.database as database
from cava.app.database import MIGRATION_VERSION_LOCATIONS, create_database_engine, upgrade_database
from cava.core.collection.domain.collection_run import CollectionRun
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, Seller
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
from cava.core.identification.domain.match_decision import Linked, MatchBasis
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.identification.infrastructure.persistence.sqlite_match_decision_repository import (
    SqliteMatchDecisionRepository,
)
from cava.core.identification.infrastructure.persistence.sqlite_product_repository import SqliteProductRepository
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId
from cava.core.planning.domain.values import PlanningMode
from cava.core.planning.infrastructure.persistence.sqlite_shopping_list_repository import SqliteShoppingListRepository
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

IDENTIFICATION_TABLES = {"products", "product_gtins", "match_decisions"}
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


def tables_of(engine: Engine) -> set[str]:
    return set(inspect(engine).get_table_names())


def revisions_of(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        return set(connection.execute(text("SELECT version_num FROM alembic_version")).scalars())


def older_rows_of(engine: Engine) -> dict[str, list[tuple[object, ...]]]:
    """Everything outside the identification branch."""
    with engine.connect() as connection:
        return {
            table: [tuple(row) for row in connection.execute(text(f"SELECT * FROM {table}"))]
            for table in sorted(tables_of(engine) - IDENTIFICATION_TABLES - {"alembic_version"})
        }


def store_older_data(engine: Engine) -> Listing:
    created = ShoppingList.create(
        ShoppingListId.new(), "Upgrade", PlanningMode.PURCHASE, [LineDraft("Fan", 2, ("fan",), False, ())], NOW
    )
    assert isinstance(created, Ok)
    SqliteShoppingListRepository(engine).add(created.value)
    source_id = SourceId("kabum")
    run = CollectionRun.start(source_id, NOW).read_succeeded().finish(NOW)
    observation = ObservedListing(
        source_id,
        "1",
        Seller("kabum", "Kabum"),
        "https://kabum.example/1",
        "Ryzen",
        Condition.NEW,
        Money.of("10.00"),
        None,
        None,
        NOW,
        identifiers=ListingIdentifiers("0730143314442", "AMD", "7600", "100-1"),
    )
    listing = Listing.first_seen(observation)
    SqliteCollectionRunRepository(engine).add(run)
    SqliteListingRepository(engine).record(listing, PriceSnapshot.of(observation, listing.listing_id, run.run_id))
    health = SourceHealth.after(run, 1, None)
    assert health is not None
    SqliteSourceHealthRepository(engine).save(health)
    return listing


def test_the_branch_comes_and_goes_without_touching_older_data(engine: Engine) -> None:
    migrate(engine, "planning_0010")
    migrate(engine, "collection_0002")
    migrate(engine, "monitoring_0001")
    listing = store_older_data(engine)
    before, tables = older_rows_of(engine), tables_of(engine)
    assert not IDENTIFICATION_TABLES & tables
    assert all(before[table] for table in ("shopping_lists", "listings", "price_snapshots", "source_health"))

    upgrade_database(engine)

    assert tables_of(engine) == tables | IDENTIFICATION_TABLES
    assert revisions_of(engine) == {"planning_0010", "collection_0002", "monitoring_0001", "identification_0001"}
    assert older_rows_of(engine) == before

    product = Product(ProductId.new(), "Ryzen", ProductIdentifiers.from_texts(("0730143314442",), "AMD", mpn="100-1"))
    assert SqliteProductRepository(engine).add(product) == Ok(None)
    decision = Linked(product.product_id, MatchBasis.EAN)
    SqliteMatchDecisionRepository(engine).save(listing.listing_id.value, decision, NOW)

    migrate(engine, "identification@base", down=True)

    assert tables_of(engine) == tables
    assert revisions_of(engine) == {"planning_0010", "collection_0002", "monitoring_0001"}
    assert older_rows_of(engine) == before

    upgrade_database(engine)

    assert SqliteProductRepository(engine).get(product.product_id) is None
    assert SqliteProductRepository(engine).add(product) == Ok(None)


def test_the_collection_branch_can_be_removed_while_decisions_exist(engine: Engine) -> None:
    upgrade_database(engine)
    product, listing_id = Product(ProductId.new(), "Ryzen"), uuid.uuid7()
    SqliteProductRepository(engine).add(product)
    decision = Linked(product.product_id, MatchBasis.MPN)
    SqliteMatchDecisionRepository(engine).save(listing_id, decision, NOW)

    migrate(engine, "collection@base", down=True)

    stored = SqliteMatchDecisionRepository(engine).get(listing_id)
    assert stored is not None
    assert stored.decision == decision
