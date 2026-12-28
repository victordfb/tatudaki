import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from cava.app.database import create_database_engine, upgrade_database
from cava.core.planning.application.ports.buy_plan_repository import BuyPlanRepository
from cava.core.planning.application.ports.shopping_list_repository import ShoppingListRepository
from cava.core.planning.domain.buy_plan import BuyPlanId, SourceOrder
from cava.core.planning.domain.shopping_list import ShoppingListId
from cava.core.planning.domain.values import OrderGroup
from cava.core.planning.infrastructure.in_memory import InMemoryBuyPlanRepository, InMemoryShoppingListRepository
from cava.core.planning.infrastructure.persistence.sqlite_buy_plan_repository import SqliteBuyPlanRepository
from cava.core.planning.infrastructure.persistence.sqlite_shopping_list_repository import (
    SqliteShoppingListRepository,
)
from tests.purchasing_world import a_buy_plan, a_planned_item, a_shopping_list, a_source_order, sao_paulo

type Repositories = tuple[ShoppingListRepository, BuyPlanRepository]


@pytest.fixture(params=["sqlite", "memory"])
def repositories(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Repositories]:
    if request.param == "memory":
        yield InMemoryShoppingListRepository(), InMemoryBuyPlanRepository()
        return
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    yield SqliteShoppingListRepository(engine), SqliteBuyPlanRepository(engine)


def an_order() -> SourceOrder:
    return a_source_order(OrderGroup("Kabum"), a_planned_item(1, "kabum-cpu", "cpu", 1, "1000.00"), shipping="10.00")


def test_the_plans_of_a_list_come_oldest_first(repositories: Repositories) -> None:
    lists, plans = repositories
    shopping_list = a_shopping_list()
    lists.add(shopping_list)
    newest = a_buy_plan(shopping_list.shopping_list_id, sao_paulo(23), an_order())
    oldest = a_buy_plan(shopping_list.shopping_list_id, sao_paulo(21), an_order())
    middle = a_buy_plan(shopping_list.shopping_list_id, sao_paulo(22), an_order())
    for plan in (newest, oldest, middle):
        plans.add(plan)

    assert plans.list_for(shopping_list.shopping_list_id) == (oldest, middle, newest)


def test_plans_made_at_the_same_instant_are_ordered_by_id_ascending(repositories: Repositories) -> None:
    lists, plans = repositories
    shopping_list = a_shopping_list()
    lists.add(shopping_list)
    ids = [BuyPlanId(uuid.UUID(int=number)) for number in (3, 1, 2)]
    for plan_id in ids:
        plans.add(a_buy_plan(shopping_list.shopping_list_id, sao_paulo(21), an_order(), buy_plan_id=plan_id))

    found = plans.list_for(shopping_list.shopping_list_id)

    assert [plan.buy_plan_id.value.int for plan in found] == [1, 2, 3]


def test_only_the_plans_of_that_list_are_returned(repositories: Repositories) -> None:
    lists, plans = repositories
    mine, theirs = a_shopping_list(name="Mine"), a_shopping_list(name="Theirs")
    lists.add(mine)
    lists.add(theirs)
    own = a_buy_plan(mine.shopping_list_id, sao_paulo(21), an_order())
    other = a_buy_plan(theirs.shopping_list_id, sao_paulo(20), an_order())
    plans.add(own)
    plans.add(other)

    assert plans.list_for(mine.shopping_list_id) == (own,)
    assert plans.list_for(theirs.shopping_list_id) == (other,)


def test_a_list_without_plans_or_unknown_gives_nothing(repositories: Repositories) -> None:
    lists, plans = repositories
    shopping_list = a_shopping_list()
    lists.add(shopping_list)

    assert plans.list_for(shopping_list.shopping_list_id) == ()
    assert plans.list_for(ShoppingListId.new()) == ()


def test_list_for_agrees_with_list_all_reversed(repositories: Repositories) -> None:
    lists, plans = repositories
    shopping_list = a_shopping_list()
    lists.add(shopping_list)
    for day in (22, 21, 23):
        plans.add(a_buy_plan(shopping_list.shopping_list_id, sao_paulo(day), an_order()))

    assert plans.list_for(shopping_list.shopping_list_id) == tuple(reversed(plans.list_all()))
