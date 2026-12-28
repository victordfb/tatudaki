import json
import os
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect, text

import cava.app.database as database
from cava.app.database import MIGRATION_VERSION_LOCATIONS, create_database_engine, upgrade_database
from cava.core.planning.application.handlers.get_plan_handler import GetPlanHandler
from cava.core.planning.application.handlers.list_plans_handler import ListPlansHandler
from cava.core.planning.application.queries.get_plan import GetPlan
from cava.core.planning.application.queries.list_plans import ListPlans
from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId, PlannedItem, SourceOrder
from cava.core.planning.domain.offer import OfferId
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, PlanningMode, ProductId, Quantity
from cava.core.planning.infrastructure.persistence.sqlite_buy_plan_repository import SqliteBuyPlanRepository
from cava.core.planning.infrastructure.persistence.sqlite_shopping_list_repository import SqliteShoppingListRepository
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok
from cava.core.shared_kernel.stored_values import instant_to_text

BEFORE, AFTER = "planning_0011", "planning_0012"
NOW = datetime(2026, 12, 28, 17, 0, tzinfo=UTC)
NEW_COLUMNS = {"refresh_failed_sources", "version_reasons"}
KABUM = OrderGroup("Kabum")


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


def columns_of(engine: Engine, table: str) -> dict[str, Any]:
    return {column["name"]: column for column in inspect(engine).get_columns(table)}


def rows_of(engine: Engine, table: str, *, without: set[str] = frozenset()) -> list[dict[str, Any]]:  # type: ignore[assignment]
    with engine.connect() as connection:
        return [
            {column: value for column, value in row.items() if column not in without}
            for row in connection.execute(text(f"SELECT * FROM {table}")).mappings()
        ]


def insert_an_old_plan(engine: Engine) -> tuple[ShoppingListId, BuyPlanId]:
    shopping_list_id, buy_plan_id = ShoppingListId.new(), BuyPlanId.new()
    values = {
        "list": str(shopping_list_id.value),
        "plan": str(buy_plan_id.value),
        "at": instant_to_text(NOW),
        "products": json.dumps(["fan"]),
    }
    with engine.begin() as connection:
        for statement in (
            "INSERT INTO shopping_lists (id, name, mode, created_at) VALUES (:list, 'Antiga', 'purchase', :at)",
            "INSERT INTO shopping_list_lines "
            "(shopping_list_id, line_number, label, quantity, accepted_product_ids, used_allowed, refs) "
            "VALUES (:list, 1, 'Fan', 2, :products, 0, '[]')",
            "INSERT INTO buy_plans (id, shopping_list_id, created_at, data_as_of) VALUES (:plan, :list, :at, :at)",
            "INSERT INTO source_orders (buy_plan_id, order_number, source, shipping) "
            "VALUES (:plan, 1, 'Kabum', '0.00')",
            "INSERT INTO planned_items (buy_plan_id, order_number, item_number, line_number, line_label, "
            "product_id, offer_id, payment_method, quantity, unit_price, refs, expected_arrival) "
            "VALUES (:plan, 1, 1, 1, 'Fan', 'fan', 'kabum-fan', 'card', 2, '20.00', '[]', '2027-01-14')",
        ):
            connection.execute(text(statement), values)
    return shopping_list_id, buy_plan_id


def a_list_and_plan(
    refresh_failed_sources: tuple[str, ...] | None = None, version_reasons: tuple[str, ...] = ()
) -> tuple[ShoppingList, BuyPlan]:
    created = ShoppingList.create(
        ShoppingListId.new(),
        "Upgrade",
        PlanningMode.PURCHASE,
        [LineDraft("Fan", 2, ("fan",), False, ("pc-1",))],
        NOW,
        deadline=date(2027, 1, 15),
    )
    assert isinstance(created, Ok)
    item = PlannedItem(
        1,
        "Fan",
        ProductId("fan"),
        OfferId("kabum-fan"),
        PaymentMethod.CARD,
        Quantity(2),
        Money.of("20.00"),
        ("pc-1",),
        date(2027, 1, 14),
    )
    plan = BuyPlan(
        BuyPlanId.new(),
        created.value.shopping_list_id,
        NOW,
        (SourceOrder(KABUM, (item,), Money.zero()),),
        NOW,
        deadline=date(2027, 1, 15),
    )
    return created.value, replace(plan, refresh_failed_sources=refresh_failed_sources, version_reasons=version_reasons)


def test_the_upgrade_adds_two_nullable_text_columns_and_touches_no_row(engine: Engine) -> None:
    migrate(engine, BEFORE)
    insert_an_old_plan(engine)
    tables = [table for table in inspect(engine).get_table_names() if table != "alembic_version"]
    before = {table: rows_of(engine, table) for table in tables}
    columns_before = {table: set(columns_of(engine, table)) for table in tables}

    migrate(engine, AFTER)

    assert {table: rows_of(engine, table, without=NEW_COLUMNS) for table in tables} == before
    added = columns_of(engine, "buy_plans")
    assert set(added) >= NEW_COLUMNS
    assert all(added[name]["nullable"] for name in NEW_COLUMNS)
    assert {
        table: set(columns_of(engine, table)) - (NEW_COLUMNS if table == "buy_plans" else set()) for table in tables
    } == columns_before
    [row] = rows_of(engine, "buy_plans")
    assert (row["refresh_failed_sources"], row["version_reasons"]) == (None, None)


def test_a_plan_saved_before_the_migration_reads_without_reasons_without_a_note_and_without_a_notice(
    engine: Engine,
) -> None:
    migrate(engine, BEFORE)
    shopping_list_id, buy_plan_id = insert_an_old_plan(engine)

    upgrade_database(engine)

    buy_plans, shopping_lists = SqliteBuyPlanRepository(engine), SqliteShoppingListRepository(engine)
    plan = buy_plans.get(buy_plan_id)
    assert plan is not None
    assert (plan.version_reasons, plan.refresh_failed_sources) == ((), None)
    view = GetPlanHandler(buy_plans, shopping_lists).handle(GetPlan(buy_plan_id.value))
    assert isinstance(view, Ok)
    assert (view.value.version, view.value.status, view.value.version_reasons) == (1, "current", ())
    assert (view.value.refresh_failed_sources, view.value.refresh_notice) == (None, None)
    listed = ListPlansHandler(buy_plans, shopping_lists).handle(ListPlans())
    assert isinstance(listed, Ok)
    [summary] = listed.value
    assert (summary.version, summary.status, summary.version_reasons) == (1, "current", ())
    assert buy_plans.list_for(shopping_list_id) == (plan,)


@pytest.mark.parametrize(
    ("failed", "reasons"),
    [
        (None, ()),
        ((), ()),
        (("Kabum",), ("total_changed",)),
        (("Kabum", "Mercado Livre"), ("total_changed", "offer_invalidated", "coupon_invalidated")),
        (("Açaí Informática",), ("deadline_changed", "completeness_changed")),
    ],
)
def test_the_note_and_the_reasons_round_trip_and_an_empty_note_differs_from_no_note(
    engine: Engine, failed: tuple[str, ...] | None, reasons: tuple[str, ...]
) -> None:
    upgrade_database(engine)
    shopping_list, plan = a_list_and_plan(refresh_failed_sources=failed, version_reasons=reasons)
    SqliteShoppingListRepository(engine).add(shopping_list)
    buy_plans = SqliteBuyPlanRepository(engine)

    buy_plans.add(plan)

    loaded = buy_plans.get(plan.buy_plan_id)
    assert loaded == plan
    assert loaded is not None
    assert loaded.refresh_failed_sources == failed
    assert loaded.version_reasons == reasons


def test_the_stored_note_is_json_text_and_no_reasons_are_stored_as_null(engine: Engine) -> None:
    upgrade_database(engine)
    shopping_list, plan = a_list_and_plan(refresh_failed_sources=("Kabum", "Pichau"))
    SqliteShoppingListRepository(engine).add(shopping_list)

    SqliteBuyPlanRepository(engine).add(plan)

    [row] = rows_of(engine, "buy_plans")
    assert json.loads(row["refresh_failed_sources"]) == ["Kabum", "Pichau"]
    assert row["version_reasons"] is None


def test_downgrading_drops_only_the_two_columns_and_keeps_every_plan_order_and_item(engine: Engine) -> None:
    upgrade_database(engine)
    shopping_list, plan = a_list_and_plan(refresh_failed_sources=("Kabum",), version_reasons=("total_changed",))
    SqliteShoppingListRepository(engine).add(shopping_list)
    buy_plans = SqliteBuyPlanRepository(engine)
    buy_plans.add(plan)
    tables = [table for table in inspect(engine).get_table_names() if table != "alembic_version"]
    saved = {table: rows_of(engine, table, without=NEW_COLUMNS) for table in tables}
    assert saved["source_orders"]
    assert saved["planned_items"]
    columns = {table: set(columns_of(engine, table)) for table in tables}

    migrate(engine, BEFORE, down=True)

    assert NEW_COLUMNS.isdisjoint(columns_of(engine, "buy_plans"))
    assert {table: set(columns_of(engine, table)) for table in tables} == {
        **columns,
        "buy_plans": columns["buy_plans"] - NEW_COLUMNS,
    }
    assert {table: rows_of(engine, table) for table in tables} == saved

    upgrade_database(engine)

    reloaded = buy_plans.get(plan.buy_plan_id)
    assert reloaded == replace(plan, refresh_failed_sources=None, version_reasons=())
