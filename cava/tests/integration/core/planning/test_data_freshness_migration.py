import json
import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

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
from cava.core.planning.domain.buy_plan import (
    AppliedCoupon,
    BuyPlan,
    BuyPlanId,
    CouponOutcome,
    ExtraItem,
    PlannedItem,
    SourceOrder,
)
from cava.core.planning.domain.cashback import CashbackKind, EarnedCashback
from cava.core.planning.domain.coupon import CouponCode
from cava.core.planning.domain.offer import OfferId
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, PlanningMode, ProductId, Quantity
from cava.core.planning.infrastructure.persistence.sqlite_buy_plan_repository import SqliteBuyPlanRepository
from cava.core.planning.infrastructure.persistence.sqlite_shopping_list_repository import SqliteShoppingListRepository
from cava.core.planning.infrastructure.persistence.sqlite_values import instant_to_text
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

BEFORE_DATA_FRESHNESS = "planning_0005"
NOW = datetime(2026, 12, 20, 17, 0, tzinfo=UTC)
CARD = PaymentMethod.CARD
FRESHNESS_COLUMNS = {"data_as_of", "uses_stale_data"}
PLAN_TABLES = (
    "buy_plans",
    "source_orders",
    "planned_items",
    "order_extras",
    "order_coupons",
    "optimistic_order_coupons",
    "order_cashback",
    "optimistic_order_cashback",
)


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


def rows_per_table(engine: Engine) -> dict[str, int]:
    with engine.connect() as connection:
        return {table: connection.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one() for table in PLAN_TABLES}


def test_a_plan_saved_before_the_migration_loads_without_an_as_of_or_flag(engine: Engine) -> None:
    migrate(engine, BEFORE_DATA_FRESHNESS)
    shopping_list_id, buy_plan_id = ShoppingListId.new(), BuyPlanId.new()
    ids = {"list": str(shopping_list_id.value), "plan": str(buy_plan_id.value), "at": instant_to_text(NOW)}
    with engine.begin() as connection:
        for statement in (
            "INSERT INTO shopping_lists (id, name, mode, created_at) VALUES (:list, 'Antiga', 'purchase', :at)",
            "INSERT INTO buy_plans (id, shopping_list_id, created_at) VALUES (:plan, :list, :at)",
            "INSERT INTO source_orders (buy_plan_id, order_number, source, shipping) "
            "VALUES (:plan, 1, 'Kabum', '0.00')",
        ):
            connection.execute(text(statement), ids)
        connection.execute(
            text(
                "INSERT INTO shopping_list_lines "
                "(shopping_list_id, line_number, label, quantity, accepted_product_ids, used_allowed, refs) "
                "VALUES (:list, 1, 'Fan', 2, :products, 0, '[]')"
            ),
            ids | {"products": json.dumps(["fan"])},
        )
        connection.execute(
            text(
                "INSERT INTO planned_items (buy_plan_id, order_number, item_number, line_number, line_label, "
                "product_id, offer_id, payment_method, quantity, unit_price, refs) "
                "VALUES (:plan, 1, 1, 1, 'Fan', 'fan', 'kabum-fan', 'card', 2, '20.00', '[]')"
            ),
            ids,
        )

    upgrade_database(engine)

    buy_plans, shopping_lists = SqliteBuyPlanRepository(engine), SqliteShoppingListRepository(engine)
    loaded = buy_plans.get(buy_plan_id)
    assert loaded is not None
    assert (loaded.data_as_of, loaded.uses_stale_data) == (None, False)
    assert loaded.pay_now == Money.of("40.00")
    view = GetPlanHandler(buy_plans, shopping_lists).handle(GetPlan(buy_plan_id.value))
    assert isinstance(view, Ok)
    assert (view.value.data_as_of, view.value.uses_stale_data) == (None, False)
    summaries = ListPlansHandler(buy_plans, shopping_lists).handle(ListPlans())
    assert isinstance(summaries, Ok)
    [summary] = summaries.value
    assert (summary.data_as_of, summary.uses_stale_data) == (None, False)


def test_downgrading_drops_the_freshness_and_keeps_every_order_and_item(engine: Engine) -> None:
    upgrade_database(engine)
    created = ShoppingList.create(
        ShoppingListId.new(), "Upgrade", PlanningMode.PURCHASE, [LineDraft("Fan", 2, ("fan",), False, ("pc-1",))], NOW
    )
    assert isinstance(created, Ok)
    price = Money.of("20.00")
    cashback = (EarnedCashback("Méliuz", CashbackKind.PORTAL, Money.of("1.00")),)
    order = SourceOrder(
        OrderGroup("Kabum"),
        (PlannedItem(1, "Fan", ProductId("fan"), OfferId("kabum-fan"), CARD, Quantity(2), price, ("pc-1",)),),
        Money.zero(),
        coupons=(AppliedCoupon(CouponCode("TATU5"), Money.of("5.00")),),
        optimistic_outcome=CouponOutcome(
            Money.zero(), (AppliedCoupon(CouponCode("TATU9"), Money.of("9.00")),), earned_cashback=cashback
        ),
        earned_cashback=cashback,
        extras=(ExtraItem(None, "Pasta", ProductId("pasta"), OfferId("kabum-pasta"), CARD, Quantity(1), price),),
    )
    plan = BuyPlan(
        BuyPlanId.new(), created.value.shopping_list_id, NOW, (order,), NOW - timedelta(days=2), uses_stale_data=True
    )
    SqliteShoppingListRepository(engine).add(created.value)
    SqliteBuyPlanRepository(engine).add(plan)
    assert rows_per_table(engine) == dict.fromkeys(PLAN_TABLES, 1)

    migrate(engine, BEFORE_DATA_FRESHNESS, down=True)

    assert not FRESHNESS_COLUMNS & {column["name"] for column in inspect(engine).get_columns("buy_plans")}
    assert rows_per_table(engine) == dict.fromkeys(PLAN_TABLES, 1)

    upgrade_database(engine)

    assert SqliteBuyPlanRepository(engine).get(plan.buy_plan_id) == replace(
        plan, data_as_of=None, uses_stale_data=False
    )
