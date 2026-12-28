from dataclasses import replace
from datetime import timedelta
from uuid import uuid7

import pytest

from cava.core.planning.application.handlers.get_plan_handler import GetPlanHandler
from cava.core.planning.application.handlers.list_plans_handler import ListPlansHandler
from cava.core.planning.application.handlers.plan_views import to_buy_plan_summary, to_buy_plan_view
from cava.core.planning.application.queries.get_plan import BuyPlanView, GetPlan, PlanNotFound
from cava.core.planning.application.queries.list_plans import BuyPlanSummary, ListPlans
from cava.core.planning.domain.buy_plan import BuyPlan
from cava.core.planning.domain.plan_versions import PlanHistory
from cava.core.planning.domain.shopping_list import ShoppingList
from cava.core.planning.domain.values import OrderGroup
from cava.core.planning.infrastructure.in_memory import InMemoryBuyPlanRepository, InMemoryShoppingListRepository
from cava.core.shared_kernel.result import Err, Ok
from tests.purchasing_world import NOW, a_buy_plan, a_planned_item, a_shopping_list, a_source_order, sao_paulo

KABUM = OrderGroup("Kabum")


class World:
    def __init__(self) -> None:
        self.shopping_lists = InMemoryShoppingListRepository()
        self.buy_plans = InMemoryBuyPlanRepository()
        self.get_plan = GetPlanHandler(self.buy_plans, self.shopping_lists)
        self.list_plans = ListPlansHandler(self.buy_plans, self.shopping_lists)

    def a_list(self, name: str = "Upgrade") -> ShoppingList:
        shopping_list = a_shopping_list(name=name)
        self.shopping_lists.add(shopping_list)
        return shopping_list

    def plan(
        self,
        shopping_list: ShoppingList,
        day: int,
        price: str = "1000.00",
        version_reasons: tuple[str, ...] = (),
        refresh_failed_sources: tuple[str, ...] | None = None,
    ) -> BuyPlan:
        order = a_source_order(
            KABUM,
            a_planned_item(1, "kabum-cpu", "cpu", 1, price),
        )
        plan = replace(
            a_buy_plan(shopping_list.shopping_list_id, sao_paulo(day), order),
            version_reasons=version_reasons,
            refresh_failed_sources=refresh_failed_sources,
        )
        self.buy_plans.add(plan)
        return plan

    def view(self, plan: BuyPlan) -> BuyPlanView:
        result = self.get_plan.handle(GetPlan(plan.buy_plan_id.value))
        assert isinstance(result, Ok)
        return result.value

    def summaries(self) -> dict[object, BuyPlanSummary]:
        result = self.list_plans.handle(ListPlans())
        assert isinstance(result, Ok)
        return {summary.buy_plan_id: summary for summary in result.value}


def test_get_plan_shows_the_version_the_status_and_the_reasons_of_every_plan_of_a_list() -> None:
    world = World()
    shopping_list = world.a_list()
    v1 = world.plan(shopping_list, 20)
    v2 = world.plan(shopping_list, 21, version_reasons=("total_changed",))
    v3 = world.plan(shopping_list, 22, version_reasons=("offer_invalidated", "deadline_changed"))

    views = [world.view(plan) for plan in (v1, v2, v3)]

    assert [(view.version, view.status) for view in views] == [(1, "superseded"), (2, "superseded"), (3, "current")]
    assert [view.version_reasons for view in views] == [
        (),
        ("total_changed",),
        ("offer_invalidated", "deadline_changed"),
    ]


def test_list_plans_shows_the_same_version_and_status_per_list_and_lists_do_not_mix() -> None:
    world = World()
    first, second = world.a_list("First"), world.a_list("Second")
    a1, a2 = world.plan(first, 20), world.plan(first, 22)
    b1 = world.plan(second, 21)

    summaries = world.summaries()

    assert [
        (summaries[plan.buy_plan_id.value].version, summaries[plan.buy_plan_id.value].status) for plan in (a1, a2, b1)
    ] == [
        (1, "superseded"),
        (2, "current"),
        (1, "current"),
    ]


def test_list_plans_keeps_its_order_newest_first() -> None:
    world = World()
    shopping_list = world.a_list()
    old, new = world.plan(shopping_list, 20), world.plan(shopping_list, 25)

    result = world.list_plans.handle(ListPlans())

    assert isinstance(result, Ok)
    assert [summary.buy_plan_id for summary in result.value] == [new.buy_plan_id.value, old.buy_plan_id.value]
    assert [summary.version_reasons for summary in result.value] == [(), ()]


def test_the_status_of_a_plan_changes_when_a_newer_one_is_saved_but_the_old_plan_itself_does_not() -> None:
    world = World()
    shopping_list = world.a_list()
    v1 = world.plan(shopping_list, 20)
    before = world.view(v1)
    assert (before.version, before.status) == (1, "current")

    world.plan(shopping_list, 21, version_reasons=("total_changed",))
    after = world.view(v1)

    assert (after.version, after.status) == (1, "superseded")
    assert world.buy_plans.get(v1.buy_plan_id) == v1
    assert replace(after, status="current") == before


def test_the_refresh_notice_names_the_sources_in_pt_br() -> None:
    world = World()
    plan = world.plan(world.a_list(), 20, refresh_failed_sources=("Kabum", "Pichau"))

    view = world.view(plan)

    assert view.refresh_failed_sources == ("Kabum", "Pichau")
    assert view.refresh_notice == "Não foi possível atualizar Kabum, Pichau; usadas ofertas com menos de 24 h"


def test_a_single_failed_source_is_named_alone() -> None:
    world = World()
    view = world.view(world.plan(world.a_list(), 20, refresh_failed_sources=("Pichau",)))

    assert view.refresh_notice == "Não foi possível atualizar Pichau; usadas ofertas com menos de 24 h"


@pytest.mark.parametrize("failed", [None, ()])
def test_a_refresh_that_worked_or_was_not_needed_has_no_notice(failed: tuple[str, ...] | None) -> None:
    world = World()
    view = world.view(world.plan(world.a_list(), 20, refresh_failed_sources=failed))

    assert view.refresh_failed_sources == failed
    assert view.refresh_notice is None


def test_a_plan_stored_before_the_migration_reads_as_no_reasons_no_note_and_no_notice() -> None:
    world = World()
    legacy = world.plan(world.a_list(), 20)

    view = world.view(legacy)

    assert (view.version_reasons, view.refresh_failed_sources, view.refresh_notice) == ((), None, None)


def test_a_plan_seen_alone_is_version_one_and_current() -> None:
    plan = a_buy_plan(
        a_shopping_list().shopping_list_id,
        NOW,
        a_source_order(
            KABUM,
            a_planned_item(1, "kabum-cpu", "cpu", 1, "10.00"),
        ),
    )

    view, summary = to_buy_plan_view(plan, "Upgrade"), to_buy_plan_summary(plan, "Upgrade")

    assert (view.version, view.status, summary.version, summary.status) == (1, "current", 1, "current")


def test_views_use_the_history_it_is_given() -> None:
    world = World()
    shopping_list = world.a_list()
    v1, v2 = world.plan(shopping_list, 20), world.plan(shopping_list, 21)
    history = PlanHistory([v1, v2])

    assert to_buy_plan_summary(v1, "Upgrade", history).status == "superseded"
    assert to_buy_plan_view(v2, "Upgrade", history).version == 2


def test_an_unknown_plan_is_still_not_found() -> None:
    world = World()
    missing = uuid7()

    assert world.get_plan.handle(GetPlan(missing)) == Err(PlanNotFound(missing))


def test_plans_created_in_the_same_minute_keep_a_stable_numbering() -> None:
    world = World()
    shopping_list = world.a_list()
    first = world.plan(shopping_list, 20)
    second = replace(
        first, buy_plan_id=type(first.buy_plan_id)(uuid7()), created_at=first.created_at + timedelta(seconds=1)
    )
    world.buy_plans.add(second)

    assert (world.view(first).version, world.view(second).version) == (1, 2)
