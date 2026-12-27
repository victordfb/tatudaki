import json
import os
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect, text

import cava.app.database as database
from cava.app.database import MIGRATION_VERSION_LOCATIONS, create_database_engine, upgrade_database
from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId, ExtraItem, PlannedItem, SourceOrder
from cava.core.planning.domain.offer import OfferId
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId, UsefulExtraDraft
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, PlanningMode, ProductId, Quantity
from cava.core.planning.infrastructure.persistence.sqlite_buy_plan_repository import SqliteBuyPlanRepository
from cava.core.planning.infrastructure.persistence.sqlite_shopping_list_repository import SqliteShoppingListRepository
from cava.core.planning.infrastructure.persistence.sqlite_values import instant_to_text
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

BEFORE_EXTRAS = "planning_0004"
NOW = datetime(2026, 12, 20, 17, 0, tzinfo=UTC)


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


def test_a_list_saved_before_the_migration_loads_with_a_cap_of_one(engine: Engine) -> None:
    migrate(engine, BEFORE_EXTRAS)
    shopping_list_id = ShoppingListId.new()
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO shopping_lists (id, name, mode, created_at) VALUES (:id, 'Antiga', 'purchase', :at)"),
            {"id": str(shopping_list_id.value), "at": instant_to_text(NOW)},
        )
        connection.execute(
            text(
                "INSERT INTO shopping_list_lines "
                "(shopping_list_id, line_number, label, quantity, accepted_product_ids, used_allowed, refs) "
                "VALUES (:id, 1, 'Fan', 2, :products, 0, :refs)"
            ),
            {"id": str(shopping_list_id.value), "products": json.dumps(["fan"]), "refs": json.dumps(["pc-1"])},
        )

    upgrade_database(engine)
    loaded = SqliteShoppingListRepository(engine).get(shopping_list_id)

    assert loaded is not None
    [line] = loaded.lines
    assert (line.label, line.quantity, line.refs, line.extra_units_cap) == ("Fan", Quantity(2), ("pc-1",), 1)
    assert loaded.useful_extras == ()


def test_downgrading_drops_the_extras_and_keeps_the_lists_and_plans(engine: Engine) -> None:
    upgrade_database(engine)
    created = ShoppingList.create(
        ShoppingListId.new(),
        "Upgrade",
        PlanningMode.PURCHASE,
        [LineDraft("Fan", 2, ("fan",), False, ("pc-1",), 0)],
        NOW,
        useful_extras=[UsefulExtraDraft("Pasta térmica", ("pasta",))],
    )
    assert isinstance(created, Ok)
    shopping_list = created.value
    fan, card, price = ProductId("fan"), PaymentMethod.CARD, Money.of("20.00")
    order = SourceOrder(
        OrderGroup("Kabum"),
        (PlannedItem(1, "Fan", fan, OfferId("kabum-fan"), card, Quantity(2), price, ("pc-1",)),),
        Money.zero(),
        extras=(ExtraItem(None, "Pasta", ProductId("pasta"), OfferId("kabum-pasta"), card, Quantity(1), price),),
    )
    plan = BuyPlan(BuyPlanId.new(), shopping_list.shopping_list_id, NOW, (order,))
    SqliteShoppingListRepository(engine).add(shopping_list)
    SqliteBuyPlanRepository(engine).add(plan)

    migrate(engine, BEFORE_EXTRAS, down=True)

    tables = set(inspect(engine).get_table_names())
    assert not tables & {"order_extras", "shopping_list_useful_extras"}
    assert "extra_units_cap" not in {column["name"] for column in inspect(engine).get_columns("shopping_list_lines")}

    upgrade_database(engine)

    loaded_list = SqliteShoppingListRepository(engine).get(shopping_list.shopping_list_id)
    assert loaded_list is not None
    assert [line.extra_units_cap for line in loaded_list.lines] == [1]
    assert loaded_list.useful_extras == ()
    assert SqliteBuyPlanRepository(engine).get(plan.buy_plan_id) == replace(
        plan, source_orders=(replace(order, extras=()),)
    )
