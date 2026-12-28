from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from cava.app.database import create_database_engine, upgrade_database
from cava.core.planning.application.commands.replan_shopping_list import ReplanShoppingList
from cava.core.planning.application.handlers.replan_shopping_list_handler import ReplanShoppingListHandler
from cava.core.planning.application.handlers.shopping_list_planner import ShoppingListPlanner
from cava.core.planning.domain.offer import Offer, OfferId, ShippingRule
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, PlanningMode, ProductId
from cava.core.planning.infrastructure.in_memory import (
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
    InMemoryShoppingListRepository,
)
from cava.core.planning.infrastructure.persistence.sqlite_buy_plan_repository import SqliteBuyPlanRepository
from cava.core.planning.infrastructure.persistence.sqlite_shopping_list_repository import SqliteShoppingListRepository
from cava.core.planning.infrastructure.solver.highs_plan_solver import HighsPlanSolver
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

NOW = datetime(2026, 12, 20, 14, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM = OrderGroup("Kabum")


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return engine


def a_list(name: str, created_at: datetime, mode: PlanningMode = PlanningMode.PURCHASE) -> ShoppingList:
    created = ShoppingList.create(
        ShoppingListId.new(), name, mode, [LineDraft("Ryzen", 2, ("ryzen",), False, ("ref",))], created_at
    )
    assert isinstance(created, Ok)
    return created.value


def an_offer(card_price: str) -> Offer:
    return Offer(
        offer_id=OfferId("kabum-ryzen"),
        product_id=ProductId("ryzen"),
        order_group=KABUM,
        condition=Condition.NEW,
        unit_prices={PaymentMethod.CARD: Money.of(card_price)},  # type: ignore[arg-type]
        stock=None,
        per_customer_limit=None,
        seen_at=NOW,
        expected_arrival=None,
    )


def rows_in(engine: Engine, table: str) -> int:
    with engine.connect() as connection:
        return int(connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())


def test_list_all_is_newest_first_then_by_id_and_reads_every_list_whole(engine: Engine) -> None:
    repository = SqliteShoppingListRepository(engine)
    oldest, middle, newest = (
        a_list("A", NOW - timedelta(days=2)),
        a_list("B", NOW - timedelta(days=1), PlanningMode.QUOTE),
        a_list("C", NOW),
    )
    for each in (middle, newest, oldest):
        repository.add(each)

    assert repository.list_all() == (newest, middle, oldest)


def test_lists_created_at_the_same_instant_are_ordered_by_id_descending(engine: Engine) -> None:
    repository = SqliteShoppingListRepository(engine)
    lists = [a_list(f"List {number}", NOW) for number in range(4)]
    for each in lists:
        repository.add(each)

    assert [each.shopping_list_id.value for each in repository.list_all()] == sorted(
        (each.shopping_list_id.value for each in lists), reverse=True
    )


def test_an_empty_database_has_no_lists(engine: Engine) -> None:
    assert SqliteShoppingListRepository(engine).list_all() == ()


def test_the_in_memory_repository_orders_like_the_sqlite_one(engine: Engine) -> None:
    sqlite, memory = SqliteShoppingListRepository(engine), InMemoryShoppingListRepository()
    lists = [a_list("A", NOW - timedelta(hours=hours)) for hours in (3, 1, 2)] + [a_list("B", NOW)] * 1
    for each in lists:
        sqlite.add(each)
        memory.add(each)

    assert memory.list_all() == sqlite.list_all()


def test_replanning_adds_a_plan_to_the_database_and_leaves_the_list_and_its_lines_unchanged(engine: Engine) -> None:
    shopping_lists, buy_plans = SqliteShoppingListRepository(engine), SqliteBuyPlanRepository(engine)
    shopping_list = a_list("Upgrade", NOW - timedelta(days=1))
    shopping_lists.add(shopping_list)
    lists_before, lines_before = rows_in(engine, "shopping_lists"), rows_in(engine, "shopping_list_lines")
    planner = ShoppingListPlanner(
        InMemoryOfferCatalog([an_offer("100.00")], [ShippingRule(KABUM, Money.zero())]),
        InMemoryCouponCatalog(),
        InMemoryCashbackCatalog(),
        HighsPlanSolver(),
    )
    handler = ReplanShoppingListHandler(shopping_lists, buy_plans, planner, FakeClock(NOW))

    first = handler.handle(ReplanShoppingList(shopping_list.shopping_list_id.value))
    second = handler.handle(ReplanShoppingList(shopping_list.shopping_list_id.value))

    assert isinstance(first, Ok)
    assert isinstance(second, Ok)
    assert first.value.real_total == Money.of("200.00")
    assert first.value.is_complete is True
    assert shopping_lists.get(shopping_list.shopping_list_id) == shopping_list
    assert (rows_in(engine, "shopping_lists"), rows_in(engine, "shopping_list_lines")) == (lists_before, lines_before)
    assert rows_in(engine, "buy_plans") == 2
    stored = buy_plans.list_all()
    assert {plan.shopping_list_id for plan in stored} == {shopping_list.shopping_list_id}
    assert {plan.buy_plan_id.value for plan in stored} == {first.value.buy_plan_id, second.value.buy_plan_id}
