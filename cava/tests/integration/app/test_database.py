from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, MetaData, inspect, text

from cava.app.database import create_database_engine, upgrade_database
from cava.core.alerts.infrastructure.persistence.tables import alerts_metadata
from cava.core.collection.infrastructure.persistence.tables import collection_metadata
from cava.core.discounts.infrastructure.persistence.cashback_tables import cashback_metadata
from cava.core.discounts.infrastructure.persistence.tables import discounts_metadata
from cava.core.identification.infrastructure.persistence.tables import identification_metadata
from cava.core.monitoring.infrastructure.persistence.tables import monitoring_metadata
from cava.core.planning.infrastructure.persistence.tables import planning_metadata
from cava.core.purchasing.infrastructure.persistence.tables import purchasing_metadata
from cava.core.watchlists.infrastructure.persistence.tables import watchlists_metadata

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
COLLECTION_TABLES = {"sellers", "listings", "collection_runs", "price_snapshots", "source_health", "shipping_quotes"}
IDENTIFICATION_TABLES = {"products", "product_gtins", "match_decisions", "review_items", "review_item_candidates"}
MONITORING_TABLES = {"watched_products", "monitoring_runs", "monitoring_run_sources", "monitoring_run_lists"}
DISCOUNTS_TABLES = {"coupons", "coupon_events", "coupon_eligible_products"}
CASHBACK_TABLES = {"cashback_rules", "cashback_providers", "cashback_provider_changes"}
PURCHASING_TABLES = {"purchase_lists", "purchases", "purchase_items"}
ALERTS_TABLES = {"alerts", "alert_deliveries"}
WATCHLISTS_TABLES = {"watchlist_items", "list_references"}
EVERY_TABLE = (
    PLANNING_TABLES
    | COLLECTION_TABLES
    | IDENTIFICATION_TABLES
    | MONITORING_TABLES
    | DISCOUNTS_TABLES
    | CASHBACK_TABLES
    | PURCHASING_TABLES
    | ALERTS_TABLES
    | WATCHLISTS_TABLES
    | {"alembic_version"}
)
HEADS = {
    "planning_0011",
    "collection_0003",
    "identification_0002",
    "monitoring_0002",
    "discounts_0002",
    "cashback_0001",
    "purchasing_0001",
    "alerts_0001",
    "watchlists_0001",
}


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    return create_database_engine(tmp_path / "cava.db")


def applied_revisions(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        return set(connection.execute(text("SELECT version_num FROM alembic_version")).scalars())


def test_upgrade_creates_the_tables_of_every_context_and_records_every_head(engine: Engine) -> None:
    upgrade_database(engine)

    assert set(inspect(engine).get_table_names()) == EVERY_TABLE
    assert applied_revisions(engine) == HEADS


def test_upgrading_an_up_to_date_database_changes_nothing(engine: Engine) -> None:
    upgrade_database(engine)

    upgrade_database(engine)

    assert set(inspect(engine).get_table_names()) == EVERY_TABLE
    assert applied_revisions(engine) == HEADS


def test_the_table_definitions_match_the_migrated_schema(engine: Engine) -> None:
    upgrade_database(engine)
    every_context = MetaData()
    for context in (
        planning_metadata,
        collection_metadata,
        identification_metadata,
        monitoring_metadata,
        discounts_metadata,
        cashback_metadata,
        purchasing_metadata,
        alerts_metadata,
        watchlists_metadata,
    ):
        for table in context.sorted_tables:
            table.to_metadata(every_context)

    with engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), every_context)

    assert differences == []


@pytest.mark.parametrize("setting", ["foreign_keys", "recursive_triggers"])
def test_every_connection_enforces_integrity(setting: str, engine: Engine) -> None:
    with engine.connect() as first, engine.connect() as second:  # two connections open at the same time
        assert first.execute(text(f"PRAGMA {setting}")).scalar_one() == 1
        assert second.execute(text(f"PRAGMA {setting}")).scalar_one() == 1
