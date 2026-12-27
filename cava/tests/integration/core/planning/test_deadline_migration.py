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
from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId, ExtraItem, PlannedItem, SourceOrder
from cava.core.planning.domain.offer import OfferId
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId, UsefulExtraDraft
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, PlanningMode, ProductId, Quantity
from cava.core.planning.infrastructure.persistence.sqlite_buy_plan_repository import SqliteBuyPlanRepository
from cava.core.planning.infrastructure.persistence.sqlite_shopping_list_repository import SqliteShoppingListRepository
from cava.core.planning.infrastructure.persistence.sqlite_values import instant_to_text
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

BEFORE_DEADLINE, WITH_DEADLINE = "planning_0006", "planning_0007"
NOW = datetime(2026, 12, 20, 17, 0, tzinfo=UTC)
CARD = PaymentMethod.CARD
NEW_COLUMNS = {
    "shopping_lists": "deadline",
    "buy_plans": "deadline",
    "planned_items": "expected_arrival",
    "order_extras": "expected_arrival",
}
SAVED_TABLES = (*NEW_COLUMNS, "shopping_list_lines", "shopping_list_useful_extras", "source_orders")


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


def rows_without_the_new_columns(engine: Engine) -> dict[str, list[dict[str, Any]]]:
    with engine.connect() as connection:
        return {
            table: [
                {column: value for column, value in row.items() if column != NEW_COLUMNS.get(table)}
                for row in connection.execute(text(f"SELECT * FROM {table}")).mappings()
            ]
            for table in SAVED_TABLES
        }


def test_a_list_and_a_plan_saved_before_the_migration_load_without_deadline_or_arrivals(engine: Engine) -> None:
    migrate(engine, BEFORE_DEADLINE)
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
            "product_id, offer_id, payment_method, quantity, unit_price, refs) "
            "VALUES (:plan, 1, 1, 1, 'Fan', 'fan', 'kabum-fan', 'card', 2, '20.00', '[]')",
            "INSERT INTO order_extras (buy_plan_id, order_number, extra_number, line_number, label, "
            "product_id, offer_id, payment_method, quantity, unit_price) "
            "VALUES (:plan, 1, 1, 1, 'Fan', 'fan', 'kabum-fan', 'card', 1, '20.00')",
        ):
            connection.execute(text(statement), values)

    upgrade_database(engine)

    buy_plans, shopping_lists = SqliteBuyPlanRepository(engine), SqliteShoppingListRepository(engine)
    shopping_list = shopping_lists.get(shopping_list_id)
    assert shopping_list is not None
    assert shopping_list.deadline is None
    view = GetPlanHandler(buy_plans, shopping_lists).handle(GetPlan(buy_plan_id.value))
    assert isinstance(view, Ok)
    assert (view.value.deadline, view.value.deadline_met, view.value.late_items) == (None, None, ())
    [order] = view.value.source_orders
    assert [item.expected_arrival for item in order.items] == [None]
    assert [extra.expected_arrival for extra in order.extras] == [None]
    assert view.value.pay_now == Money.of("60.00")
    summaries = ListPlansHandler(buy_plans, shopping_lists).handle(ListPlans())
    assert isinstance(summaries, Ok)
    [summary] = summaries.value
    assert (summary.deadline, summary.deadline_met) == (None, None)


def test_downgrading_drops_the_deadline_and_keeps_every_list_order_and_item(engine: Engine) -> None:
    upgrade_database(engine)
    deadline, late_arrival = date(2027, 1, 15), date(2027, 1, 18)
    created = ShoppingList.create(
        ShoppingListId.new(),
        "Upgrade",
        PlanningMode.PURCHASE,
        [LineDraft("Fan", 2, ("fan",), False, ("pc-1",))],
        NOW,
        useful_extras=[UsefulExtraDraft("Pasta", ("pasta",))],
        deadline=deadline,
    )
    assert isinstance(created, Ok)
    price = Money.of("20.00")
    fan = PlannedItem(
        1, "Fan", ProductId("fan"), OfferId("kabum-fan"), CARD, Quantity(2), price, ("pc-1",), late_arrival
    )
    pasta = ExtraItem(None, "Pasta", ProductId("pasta"), OfferId("kabum-pasta"), CARD, Quantity(1), price, deadline)
    order = SourceOrder(OrderGroup("Kabum"), (fan,), Money.zero(), extras=(pasta,))
    plan = BuyPlan(BuyPlanId.new(), created.value.shopping_list_id, NOW, (order,), NOW, deadline=deadline)
    buy_plans, shopping_lists = SqliteBuyPlanRepository(engine), SqliteShoppingListRepository(engine)
    shopping_lists.add(created.value)
    buy_plans.add(plan)
    migrate(engine, WITH_DEADLINE, down=True)  # so that only the columns of this migration differ below
    saved_rows = rows_without_the_new_columns(engine)
    assert all(len(rows) == 1 for rows in saved_rows.values())

    migrate(engine, BEFORE_DEADLINE, down=True)

    for table, column in NEW_COLUMNS.items():
        assert column not in {existing["name"] for existing in inspect(engine).get_columns(table)}
    assert rows_without_the_new_columns(engine) == saved_rows

    upgrade_database(engine)

    undated_order = replace(
        order, items=(replace(fan, expected_arrival=None),), extras=(replace(pasta, expected_arrival=None),)
    )
    assert shopping_lists.get(created.value.shopping_list_id) == replace(created.value, deadline=None)
    assert buy_plans.get(plan.buy_plan_id) == replace(plan, source_orders=(undated_order,), deadline=None)
