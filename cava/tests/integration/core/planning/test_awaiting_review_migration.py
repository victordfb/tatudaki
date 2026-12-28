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
from cava.core.planning.application.queries.get_plan import GetPlan
from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId, ExtraItem, PlannedItem, SourceOrder
from cava.core.planning.domain.offer import OfferId
from cava.core.planning.domain.plan_problem import UnfulfillableLine, UnfulfillableReason
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId, UsefulExtraDraft
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, PlanningMode, ProductId, Quantity
from cava.core.planning.infrastructure.persistence.sqlite_buy_plan_repository import SqliteBuyPlanRepository
from cava.core.planning.infrastructure.persistence.sqlite_shopping_list_repository import SqliteShoppingListRepository
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok
from cava.core.shared_kernel.stored_values import instant_to_text

BEFORE, WITH_COUNT = "planning_0008", "planning_0009"
NOW = datetime(2026, 12, 20, 17, 0, tzinfo=UTC)
CARD = PaymentMethod.CARD
NEW_COLUMN = "listings_awaiting_review"
FILLED_TABLES = {
    "shopping_lists",
    "shopping_list_lines",
    "shopping_list_useful_extras",
    "buy_plans",
    "unfulfillable_lines",
    "source_orders",
    "planned_items",
    "order_extras",
}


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


def columns_of(engine: Engine) -> dict[str, set[str]]:
    inspector = inspect(engine)
    return {
        table: {column["name"] for column in inspector.get_columns(table)}
        for table in inspector.get_table_names()
        if table != "alembic_version"
    }


def rows_without_the_new_column(engine: Engine) -> dict[str, list[dict[str, Any]]]:
    with engine.connect() as connection:
        return {
            table: [
                {column: value for column, value in row.items() if column != NEW_COLUMN}
                for row in connection.execute(text(f"SELECT * FROM {table}")).mappings()
            ]
            for table in columns_of(engine)
        }


def test_a_plan_saved_before_the_migration_loads_without_a_count_and_every_row_stays(engine: Engine) -> None:
    migrate(engine, BEFORE)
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
            "INSERT INTO buy_plans (id, shopping_list_id, created_at, data_as_of, proven_optimal) "
            "VALUES (:plan, :list, :at, :at, 1)",
            "INSERT INTO source_orders (buy_plan_id, order_number, source, shipping) "
            "VALUES (:plan, 1, 'Kabum', '0.00')",
            "INSERT INTO planned_items (buy_plan_id, order_number, item_number, line_number, line_label, "
            "product_id, offer_id, payment_method, quantity, unit_price, refs) "
            "VALUES (:plan, 1, 1, 1, 'Fan', 'fan', 'kabum-fan', 'card', 2, '20.00', '[]')",
        ):
            connection.execute(text(statement), values)
    before, columns_before = rows_without_the_new_column(engine), columns_of(engine)

    migrate(engine, WITH_COUNT)

    assert rows_without_the_new_column(engine) == before
    assert columns_of(engine) == {
        **columns_before,
        "buy_plans": columns_before["buy_plans"] | {NEW_COLUMN},
    }
    upgrade_database(engine)
    plan = SqliteBuyPlanRepository(engine).get(buy_plan_id)
    assert plan is not None
    assert plan.listings_awaiting_review is None
    handler = GetPlanHandler(SqliteBuyPlanRepository(engine), SqliteShoppingListRepository(engine))
    result = handler.handle(GetPlan(buy_plan_id.value))
    assert isinstance(result, Ok)
    assert (result.value.listings_awaiting_review, result.value.awaiting_review_notice) == (None, None)
    assert (result.value.real_total, result.value.proven_optimal) == (Money.of("40.00"), True)


def test_downgrading_drops_only_the_count_and_keeps_every_order_and_item(engine: Engine) -> None:
    upgrade_database(engine)
    arrival = date(2027, 1, 14)
    created = ShoppingList.create(
        ShoppingListId.new(),
        "Upgrade",
        PlanningMode.PURCHASE,
        [LineDraft("Fan", 2, ("fan",), False, ("pc-1",)), LineDraft("SSD", 1, ("ssd",), False, ())],
        NOW,
        useful_extras=[UsefulExtraDraft("Pasta", ("pasta",))],
        deadline=date(2027, 1, 15),
    )
    assert isinstance(created, Ok)
    price = Money.of("20.00")
    fan = PlannedItem(1, "Fan", ProductId("fan"), OfferId("kabum-fan"), CARD, Quantity(2), price, ("pc-1",), arrival)
    pasta = ExtraItem(None, "Pasta", ProductId("pasta"), OfferId("kabum-pasta"), CARD, Quantity(1), price, arrival)
    plan = BuyPlan(
        BuyPlanId.new(),
        created.value.shopping_list_id,
        NOW,
        (SourceOrder(OrderGroup("Kabum"), (fan,), Money.zero(), extras=(pasta,)),),
        NOW,
        deadline=date(2027, 1, 15),
        unfulfillable_lines=(UnfulfillableLine(2, "SSD", Quantity(1), UnfulfillableReason.NO_OFFERS, ()),),
        proven_optimal=True,
        cheapest_per_item_total=Money.of("40.00"),
        listings_awaiting_review=2,
    )
    buy_plans, shopping_lists = SqliteBuyPlanRepository(engine), SqliteShoppingListRepository(engine)
    shopping_lists.add(created.value)
    buy_plans.add(plan)
    migrate(engine, WITH_COUNT, down=True)  # so that only the column of this migration differs below
    saved_rows, columns = rows_without_the_new_column(engine), columns_of(engine)
    assert {table for table, rows in saved_rows.items() if rows} == FILLED_TABLES

    migrate(engine, BEFORE, down=True)

    assert columns_of(engine) == {**columns, "buy_plans": columns["buy_plans"] - {NEW_COLUMN}}
    assert rows_without_the_new_column(engine) == saved_rows

    upgrade_database(engine)

    assert shopping_lists.get(created.value.shopping_list_id) == created.value
    assert buy_plans.get(plan.buy_plan_id) == replace(plan, listings_awaiting_review=None)
