import uuid
from dataclasses import dataclass

import pytest

from cava.core.planning.application.commands.replan_shopping_list import (
    ReplanShoppingList,
    ShoppingListNotReplannable,
    ShoppingListReplanned,
)
from cava.core.planning.application.handlers.replan_shopping_list_handler import ReplanShoppingListHandler
from cava.core.planning.application.handlers.shopping_list_planner import ShoppingListPlanner
from cava.core.planning.application.ports.recorded_purchases import PurchaseListState, PurchaseTracking
from cava.core.planning.domain.shopping_list import ShoppingListId
from cava.core.planning.infrastructure.in_memory import (
    InMemoryBuyPlanRepository,
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
    InMemoryShoppingListRepository,
)
from cava.core.shared_kernel.clock import FakeClock
from cava.core.shared_kernel.result import Err, Ok
from tests.purchasing_world import NOW, a_shopping_list
from tests.unit.core.planning.application.test_replan_remaining_handler import OFFERS, SHIPPING, SpySolver


@dataclass
class Tracked:
    tracking: PurchaseTracking

    def tracking_of(self, shopping_list_id: ShoppingListId) -> PurchaseTracking:
        return self.tracking


def handler_for(tracking: PurchaseTracking | None):  # type: ignore[no-untyped-def]
    shopping_lists, buy_plans, solver = InMemoryShoppingListRepository(), InMemoryBuyPlanRepository(), SpySolver()
    shopping_list = a_shopping_list()
    shopping_lists.add(shopping_list)
    planner = ShoppingListPlanner(
        InMemoryOfferCatalog(OFFERS, SHIPPING), InMemoryCouponCatalog(), InMemoryCashbackCatalog(), solver
    )
    handler = ReplanShoppingListHandler(
        shopping_lists, buy_plans, planner, FakeClock(NOW), None if tracking is None else Tracked(tracking)
    )
    return handler, shopping_list.shopping_list_id.value, buy_plans, solver


def test_a_frozen_list_is_not_planned_again_as_a_whole() -> None:
    handler, list_id, buy_plans, solver = handler_for(PurchaseTracking(PurchaseListState.TO_BUY, True))

    result = handler.handle(ReplanShoppingList(list_id))

    assert result == Err(ShoppingListNotReplannable(list_id, "frozen"))
    assert buy_plans.list_all() == ()
    assert solver.problems == []


def test_a_dismissed_list_is_never_planned_again() -> None:
    handler, list_id, buy_plans, _ = handler_for(PurchaseTracking(PurchaseListState.DISMISSED, False))

    result = handler.handle(ReplanShoppingList(list_id))

    assert result == Err(ShoppingListNotReplannable(list_id, "dismissed"))
    assert buy_plans.list_all() == ()


def test_dismissed_wins_over_frozen() -> None:
    handler, list_id, _, _ = handler_for(PurchaseTracking(PurchaseListState.DISMISSED, True))

    assert handler.handle(ReplanShoppingList(list_id)) == Err(ShoppingListNotReplannable(list_id, "dismissed"))


@pytest.mark.parametrize(
    "tracking",
    [
        PurchaseTracking(),
        PurchaseTracking(PurchaseListState.NOT_MARKED, False),
        PurchaseTracking(PurchaseListState.TO_BUY, False),
        None,
    ],
)
def test_a_list_not_marked_or_marked_but_not_frozen_is_planned_as_usual(tracking: PurchaseTracking | None) -> None:
    handler, list_id, buy_plans, _ = handler_for(tracking)

    result = handler.handle(ReplanShoppingList(list_id))

    assert isinstance(result, Ok)
    assert isinstance(result.value, ShoppingListReplanned)
    assert len(buy_plans.list_all()) == 1


def test_an_unknown_list_is_still_unknown_before_the_guard() -> None:
    handler, _, _, _ = handler_for(PurchaseTracking(PurchaseListState.TO_BUY, True))

    result = handler.handle(ReplanShoppingList(uuid.uuid7()))

    assert isinstance(result, Err)
    assert type(result.error).__name__ == "UnknownShoppingList"


def test_the_refusal_explains_itself() -> None:
    list_id = uuid.uuid7()

    assert "frozen" in ShoppingListNotReplannable(list_id, "frozen").message
    assert "dismissed" in ShoppingListNotReplannable(list_id, "dismissed").message
