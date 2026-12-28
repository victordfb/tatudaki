import logging
from typing import Never
from uuid import UUID, uuid7

import pytest

from cava.core.monitoring.application.ports.monitored_scope import SavedList
from cava.core.monitoring.domain.monitoring_run import ListOutcome
from cava.core.monitoring.infrastructure.planning_list_replanner import PlanningListReplanner
from cava.core.monitoring.infrastructure.purchasing_open_lists import (
    PurchasingOpenPurchaseLists,
    ReplannableSavedLists,
)
from cava.core.planning.application.commands.replan_shopping_list import (
    ReplanShoppingList,
    ReplanShoppingListError,
    ShoppingListNotReplannable,
    ShoppingListReplanned,
)
from cava.core.purchasing.application.queries.list_purchase_lists import ListPurchaseLists, PurchaseListView
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result
from tests.purchasing_world import NOW


class FakePurchaseLists:
    """Answers like `ListPurchaseListsHandler`: dismissed lists only when asked for."""

    def __init__(self, *views: PurchaseListView) -> None:
        self.views = views
        self.asked: list[ListPurchaseLists] = []

    def handle(self, request: ListPurchaseLists) -> Result[tuple[PurchaseListView, ...], Never]:
        self.asked.append(request)
        return Ok(tuple(view for view in self.views if request.include_dismissed or view.status != "dismissed"))


def view(
    list_id: UUID | None = None,
    *,
    status: str = "to_buy",
    frozen: bool = False,
    product_ids: tuple[str, ...] = (),
    name: str = "Upgrade",
) -> PurchaseListView:
    return PurchaseListView(
        shopping_list_id=list_id or uuid7(),
        name=name,
        status=status,  # type: ignore[arg-type]
        origin="desktop",
        marked_at=NOW,
        frozen=frozen,
        automatically_replannable=status == "to_buy" and not frozen,
        plan_version=1,
        recorded_orders=1 if frozen else 0,
        total_orders=2,
        planned_total=Money.zero(),
        amount_paid=Money.zero(),
        deviation_amount=Money.zero(),
        deviation_percent=None,
        product_ids=product_ids,
    )


class FakeSavedLists:
    def __init__(self, *saved: SavedList) -> None:
        self.saved = saved

    def saved_lists(self) -> tuple[SavedList, ...]:
        return self.saved


def test_the_products_of_every_list_to_buy_are_collected_frozen_or_not() -> None:
    first, second = uuid7(), uuid7()
    fake = FakePurchaseLists(
        view(product_ids=(str(first),)), view(frozen=True, product_ids=(str(second),)), view(product_ids=())
    )

    assert PurchasingOpenPurchaseLists(fake).product_ids() == (first, second)
    assert fake.asked == [ListPurchaseLists(include_dismissed=False)]


def test_the_products_of_a_dismissed_list_are_not_collected() -> None:
    kept, gone = uuid7(), uuid7()
    fake = FakePurchaseLists(view(product_ids=(str(kept),)), view(status="dismissed", product_ids=(str(gone),)))

    assert PurchasingOpenPurchaseLists(fake).product_ids() == (kept,)


def test_nothing_marked_collects_nothing() -> None:
    assert PurchasingOpenPurchaseLists(FakePurchaseLists()).product_ids() == ()


def test_a_product_id_that_is_not_a_cava_product_is_left_out_with_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    product = uuid7()
    fake = FakePurchaseLists(view(name="Upgrade", product_ids=("ryzen-5-7600", str(product))))

    with caplog.at_level(logging.WARNING):
        collected = PurchasingOpenPurchaseLists(fake).product_ids()

    assert collected == (product,)
    assert "ryzen-5-7600" in caplog.text
    assert "Upgrade" in caplog.text


def test_a_run_re_plans_the_lists_that_are_not_marked_or_marked_and_not_frozen() -> None:
    plain, marked_only = SavedList(uuid7(), "Plain", ()), SavedList(uuid7(), "Marked", ())
    fake = FakePurchaseLists(view(marked_only.shopping_list_id))

    result = ReplannableSavedLists(FakeSavedLists(plain, marked_only), fake).saved_lists()

    assert result == (plain, marked_only)
    assert fake.asked == [ListPurchaseLists(include_dismissed=True)]


def test_a_frozen_list_is_not_re_planned_as_a_whole() -> None:
    plain, frozen = SavedList(uuid7(), "Plain", ()), SavedList(uuid7(), "Frozen", ())
    fake = FakePurchaseLists(view(frozen.shopping_list_id, frozen=True))

    assert ReplannableSavedLists(FakeSavedLists(frozen, plain), fake).saved_lists() == (plain,)


def test_a_dismissed_list_is_not_re_planned_even_when_it_was_never_frozen() -> None:
    plain, dismissed = SavedList(uuid7(), "Plain", ()), SavedList(uuid7(), "Gone", ())
    fake = FakePurchaseLists(view(dismissed.shopping_list_id, status="dismissed"))

    assert ReplannableSavedLists(FakeSavedLists(plain, dismissed), fake).saved_lists() == (plain,)


def test_the_order_of_the_saved_lists_is_kept() -> None:
    saved = tuple(SavedList(uuid7(), f"List {number}", ()) for number in range(4))
    fake = FakePurchaseLists(view(saved[1].shopping_list_id, frozen=True))

    assert ReplannableSavedLists(FakeSavedLists(*saved), fake).saved_lists() == (saved[0], saved[2], saved[3])


class Replanning:
    def __init__(self, answer: Result[ShoppingListReplanned, ReplanShoppingListError]) -> None:
        self.answer = answer
        self.received: list[ReplanShoppingList] = []

    def handle(self, request: ReplanShoppingList) -> Result[ShoppingListReplanned, ReplanShoppingListError]:
        self.received.append(request)
        return self.answer


@pytest.mark.parametrize("reason", ["frozen", "dismissed"])
def test_a_list_the_planning_refuses_is_a_failed_list_of_kind_not_replannable(reason: str) -> None:
    list_id = uuid7()
    error = ShoppingListNotReplannable(list_id, reason)  # type: ignore[arg-type]
    replanning = Replanning(Err(error))

    result = PlanningListReplanner(replanning).replan(SavedList(list_id, "Upgrade", ()))

    assert (result.outcome, result.failure_kind, result.failure_detail) == (
        ListOutcome.FAILED,
        "not_replannable",
        error.message,
    )
