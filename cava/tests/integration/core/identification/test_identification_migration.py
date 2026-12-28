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
from cava.core.identification.domain.match_decision import (
    Conflict,
    Doubtful,
    Ignored,
    Linked,
    MatchBasis,
    MatchDecision,
    Unmatched,
)
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.identification.domain.review_item import JudgedCodes, ReviewCandidate, ReviewItem
from cava.core.identification.infrastructure.persistence.sqlite_match_decision_repository import (
    SqliteMatchDecisionRepository,
)
from cava.core.identification.infrastructure.persistence.sqlite_product_repository import SqliteProductRepository
from cava.core.identification.infrastructure.persistence.sqlite_review_item_repository import (
    SqliteReviewItemRepository,
)
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId
from cava.core.planning.domain.values import PlanningMode
from cava.core.planning.infrastructure.persistence.sqlite_shopping_list_repository import SqliteShoppingListRepository
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

FIRST_TABLES = {"products", "product_gtins", "match_decisions"}
REVIEW_TABLES = {"review_items", "review_item_candidates"}
IDENTIFICATION_TABLES = FIRST_TABLES | REVIEW_TABLES
NOW = datetime(2026, 12, 27, 11, 0, tzinfo=UTC)


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    return create_database_engine(tmp_path / "cava.db")


DISCOUNTS_TABLES = {"coupons", "coupon_events", "coupon_eligible_products"}
CASHBACK_TABLES = {"cashback_rules", "cashback_providers", "cashback_provider_changes"}
SHIPPING_TABLES = {"shipping_quotes"}
MONITORING_RUN_TABLES = {"monitoring_runs", "monitoring_run_sources", "monitoring_run_lists"}
PURCHASING_TABLES = {"purchase_lists", "purchases", "purchase_items"}
ALERTS_TABLES = {"alerts", "alert_deliveries"}
WATCHLISTS_TABLES = {"watchlist_items", "list_references"}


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


def rows_of(engine: Engine, tables: set[str]) -> dict[str, list[tuple[object, ...]]]:
    with engine.connect() as connection:
        return {
            table: [tuple(row) for row in connection.execute(text(f"SELECT * FROM {table} ORDER BY 1"))]
            for table in sorted(tables)
        }


def older_rows_of(engine: Engine) -> dict[str, list[tuple[object, ...]]]:
    """Everything outside the identification branch."""
    newer = (
        IDENTIFICATION_TABLES
        | DISCOUNTS_TABLES
        | CASHBACK_TABLES
        | MONITORING_RUN_TABLES
        | SHIPPING_TABLES
        | PURCHASING_TABLES
        | ALERTS_TABLES
        | WATCHLISTS_TABLES
        | {"alembic_version"}
    )
    return rows_of(engine, tables_of(engine) - newer)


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

    assert tables_of(engine) == (
        tables
        | IDENTIFICATION_TABLES
        | DISCOUNTS_TABLES
        | CASHBACK_TABLES
        | MONITORING_RUN_TABLES
        | SHIPPING_TABLES
        | PURCHASING_TABLES
        | ALERTS_TABLES
        | WATCHLISTS_TABLES
    )
    assert revisions_of(engine) == {
        "planning_0011",
        "collection_0003",
        "monitoring_0002",
        "identification_0002",
        "discounts_0002",
        "cashback_0001",
        "purchasing_0001",
        "alerts_0001",
        "watchlists_0001",
    }
    assert older_rows_of(engine) == before

    product = Product(ProductId.new(), "Ryzen", ProductIdentifiers.from_texts(("0730143314442",), "AMD", mpn="100-1"))
    assert SqliteProductRepository(engine).add(product) == Ok(None)
    decision = Linked(product.product_id, MatchBasis.EAN)
    SqliteMatchDecisionRepository(engine).save(listing.listing_id.value, decision, NOW)

    migrate(engine, "identification@base", down=True)

    assert tables_of(engine) == (
        tables
        | DISCOUNTS_TABLES
        | CASHBACK_TABLES
        | MONITORING_RUN_TABLES
        | SHIPPING_TABLES
        | PURCHASING_TABLES
        | ALERTS_TABLES
        | WATCHLISTS_TABLES
    )
    assert revisions_of(engine) == {
        "planning_0011",
        "collection_0003",
        "monitoring_0002",
        "discounts_0002",
        "cashback_0001",
        "purchasing_0001",
        "alerts_0001",
        "watchlists_0001",
    }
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


def test_the_review_tables_come_and_go_and_only_unreadable_decisions_are_lost(engine: Engine) -> None:
    for revision in ("planning_0011", "collection_0002", "monitoring_0001", "identification_0001"):
        migrate(engine, revision)
    store_older_data(engine)
    one, two = (
        Product(ProductId.new(), "One", ProductIdentifiers.from_texts(("0730143314442",), "AMD", "Ryzen", "100-1")),
        Product(ProductId.new(), "Two"),
    )
    decisions = SqliteMatchDecisionRepository(engine)
    for product in (one, two):
        assert SqliteProductRepository(engine).add(product) == Ok(None)
    readable: tuple[MatchDecision, ...] = (
        Linked(one.product_id, MatchBasis.EAN),
        Linked(two.product_id, MatchBasis.MPN),
        Conflict(one.product_id, two.product_id),
        Unmatched(),
    )
    for decision in readable:
        decisions.save(uuid.uuid7(), decision, NOW)
    older_tables = tables_of(engine) - {"alembic_version"}
    before = rows_of(engine, older_tables)
    assert (len(before["match_decisions"]), len(before["products"]), len(before["product_gtins"])) == (4, 2, 1)

    upgrade_database(engine)

    assert tables_of(engine) - {"alembic_version"} == (
        older_tables
        | REVIEW_TABLES
        | DISCOUNTS_TABLES
        | CASHBACK_TABLES
        | MONITORING_RUN_TABLES
        | SHIPPING_TABLES
        | PURCHASING_TABLES
        | ALERTS_TABLES
        | WATCHLISTS_TABLES
    )
    assert rows_of(engine, older_tables) == before
    assert SqliteReviewItemRepository(engine).open_items() == ()

    unreadable: tuple[MatchDecision, ...] = (
        Doubtful(),
        Ignored(),
        Linked(one.product_id, MatchBasis.TEXT),
        Linked(two.product_id, MatchBasis.ANSWER),
    )
    for decision in unreadable:
        decisions.save(uuid.uuid7(), decision, NOW)
    candidate = ReviewCandidate(one.product_id, MatchBasis.TEXT, 80)
    SqliteReviewItemRepository(engine).save(ReviewItem.opened(uuid.uuid7(), JudgedCodes(), (candidate,), NOW))

    migrate(engine, "identification_0001", down=True)

    assert tables_of(engine) - {"alembic_version"} == (
        older_tables
        | DISCOUNTS_TABLES
        | CASHBACK_TABLES
        | MONITORING_RUN_TABLES
        | SHIPPING_TABLES
        | PURCHASING_TABLES
        | ALERTS_TABLES
        | WATCHLISTS_TABLES
    )
    assert rows_of(engine, older_tables) == before
    assert revisions_of(engine) == {
        "planning_0011",
        "collection_0003",
        "monitoring_0002",
        "identification_0001",
        "discounts_0002",
        "cashback_0001",
        "purchasing_0001",
        "alerts_0001",
        "watchlists_0001",
    }

    upgrade_database(engine)
    assert SqliteReviewItemRepository(engine).open_items() == ()


def test_the_remembered_answer_is_found_through_an_index(engine: Engine) -> None:
    upgrade_database(engine)

    indexes = {index["name"]: index for index in inspect(engine).get_indexes("review_items")}

    assert indexes.keys() == {"uq_review_items_open_listing", "ix_review_items_listing_id"}
    assert indexes["ix_review_items_listing_id"]["column_names"] == ["listing_id"]
    assert not indexes["ix_review_items_listing_id"]["unique"]
    with engine.connect() as connection:
        plan = connection.execute(
            text("EXPLAIN QUERY PLAN SELECT * FROM review_items WHERE listing_id = 'x' AND status = 'answered'")
        ).all()
    assert any("ix_review_items_listing_id" in row.detail for row in plan)
