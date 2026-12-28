import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect, text

import cava.app.database as database
from cava.app.database import MIGRATION_VERSION_LOCATIONS, create_database_engine, upgrade_database
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.identification.infrastructure.persistence.sqlite_product_repository import SqliteProductRepository
from cava.core.monitoring.domain.watched_product import WatchedProduct
from cava.core.monitoring.infrastructure.persistence.sqlite_watched_product_repository import (
    SqliteWatchedProductRepository,
)
from cava.core.shared_kernel.result import Ok

NOW = datetime(2026, 12, 27, 11, 0, tzinfo=UTC)
DISCOUNTS_TABLES = {"coupons", "coupon_events", "coupon_eligible_products"}
CASHBACK_TABLES = {"cashback_rules", "cashback_providers", "cashback_provider_changes"}
OLDER_HEADS = {"planning_0012", "collection_0002", "identification_0002"}
RUN_TABLES = {"monitoring_runs", "monitoring_run_sources", "monitoring_run_lists"}
SHIPPING_TABLES = {"shipping_quotes"}
PURCHASING_TABLES = {"purchase_lists", "purchases", "purchase_items"}
ALERTS_TABLES = {"alerts", "alert_deliveries"}
WATCHLISTS_TABLES = {"watchlist_items", "list_references"}
CURRENT_OLDER_HEADS = (OLDER_HEADS - {"collection_0002"}) | {"collection_0003"}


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


def test_the_branch_comes_and_goes_without_touching_the_products(engine: Engine) -> None:
    for revision in sorted(OLDER_HEADS):
        migrate(engine, revision)
    products, watched = SqliteProductRepository(engine), SqliteWatchedProductRepository(engine)
    product = Product(ProductId.new(), "Ryzen", ProductIdentifiers.from_texts(("0730143314442",), "AMD", mpn="100-1"))
    assert products.add(product) == Ok(None)
    tables = tables_of(engine)
    assert "watched_products" not in tables

    upgrade_database(engine)

    assert (
        tables_of(engine)
        == tables
        | {"watched_products"}
        | RUN_TABLES
        | DISCOUNTS_TABLES
        | CASHBACK_TABLES
        | SHIPPING_TABLES
        | PURCHASING_TABLES
        | ALERTS_TABLES
        | WATCHLISTS_TABLES
    )
    assert revisions_of(engine) == CURRENT_OLDER_HEADS | {
        "monitoring_0002",
        "discounts_0002",
        "cashback_0001",
        "purchasing_0001",
        "alerts_0001",
        "watchlists_0001",
    }
    assert products.get(product.product_id) == product
    watched.watch(WatchedProduct(product.product_id.value, NOW))

    migrate(engine, "monitoring@base", down=True)

    assert (
        tables_of(engine)
        == tables
        | DISCOUNTS_TABLES
        | CASHBACK_TABLES
        | SHIPPING_TABLES
        | PURCHASING_TABLES
        | ALERTS_TABLES
        | WATCHLISTS_TABLES
    )
    assert revisions_of(engine) == CURRENT_OLDER_HEADS | {
        "discounts_0002",
        "cashback_0001",
        "purchasing_0001",
        "alerts_0001",
        "watchlists_0001",
    }
    assert products.get(product.product_id) == product

    upgrade_database(engine)

    assert watched.list_all() == ()


def test_the_identification_branch_can_be_removed_while_products_are_watched(engine: Engine) -> None:
    upgrade_database(engine)
    products, watched = SqliteProductRepository(engine), SqliteWatchedProductRepository(engine)
    product = Product(ProductId.new(), "Ryzen")
    products.add(product)
    entry = WatchedProduct(product.product_id.value, NOW)
    watched.watch(entry)

    migrate(engine, "identification@base", down=True)

    assert watched.list_all() == (entry,)
