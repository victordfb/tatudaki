from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from cava.core.planning.application.handlers.list_plans_handler import ListPlansHandler
from cava.core.planning.application.queries.list_plans import BuyPlanSummary, ListPlans
from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId
from cava.core.planning.domain.cashback import CashbackKind, CashbackRule
from cava.core.planning.domain.offer import Offer, OfferId, ShippingRule
from cava.core.planning.domain.plan_problem import (
    Allocation,
    PlanProblem,
    PlanSolution,
    UnfulfillableLine,
    UnfulfillableReason,
)
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, PlanningMode, ProductId, Quantity
from cava.core.planning.infrastructure.in_memory import InMemoryBuyPlanRepository, InMemoryShoppingListRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

MORNING = datetime(2026, 12, 20, 9, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM = OrderGroup("Kabum")
RYZEN = Offer(
    offer_id=OfferId("kabum-ryzen-5-7600"),
    product_id=ProductId("ryzen-5-7600"),
    order_group=KABUM,
    condition=Condition.NEW,
    unit_prices=frozendict({PaymentMethod.CARD: Money.of("1049.00")}),
    stock=None,
    per_customer_limit=None,
    seen_at=MORNING,
    expected_arrival=None,
)


def a_saved_plan(
    shopping_lists: InMemoryShoppingListRepository,
    buy_plans: InMemoryBuyPlanRepository,
    name: str,
    units: int,
    created_at: datetime,
    cashback_rules: tuple[CashbackRule, ...] = (),
) -> BuyPlan:
    created = ShoppingList.create(
        ShoppingListId.new(),
        name,
        PlanningMode.PURCHASE,
        [LineDraft("Ryzen", units, ("ryzen-5-7600",), False, ())],
        created_at,
    )
    assert isinstance(created, Ok)
    built = PlanProblem.build(
        created.value.lines,
        [RYZEN],
        [ShippingRule(KABUM, Money.of("10.00"))],
        cashback_rules=cashback_rules,
        planned_at=created_at,
    )
    assert isinstance(built, Ok)
    solution = PlanSolution((Allocation(1, RYZEN.offer_id, PaymentMethod.CARD, Quantity(units)),), proven_optimal=True)
    plan = BuyPlan.from_solution(BuyPlanId.new(), created.value, built.value, solution, created_at)
    shopping_lists.add(created.value)
    buy_plans.add(plan)
    return plan


def test_lists_summaries_newest_first() -> None:
    shopping_lists = InMemoryShoppingListRepository()
    buy_plans = InMemoryBuyPlanRepository()
    older = a_saved_plan(shopping_lists, buy_plans, "Older", 1, MORNING)
    newer = a_saved_plan(shopping_lists, buy_plans, "Newer", 2, MORNING + timedelta(hours=1))

    result = ListPlansHandler(buy_plans, shopping_lists).handle(ListPlans())

    assert result == Ok(
        (
            BuyPlanSummary(
                buy_plan_id=newer.buy_plan_id.value,
                shopping_list_id=newer.shopping_list_id.value,
                shopping_list_name="Newer",
                created_at=MORNING + timedelta(hours=1),
                source_order_count=1,
                pay_now=Money.of("2108.00"),
                cashback=Money.zero(),
                real_total=Money.of("2108.00"),
                data_as_of=MORNING,
                uses_stale_data=False,
                deadline=None,
                deadline_met=None,
                is_complete=True,
                proven_optimal=True,
            ),
            BuyPlanSummary(
                buy_plan_id=older.buy_plan_id.value,
                shopping_list_id=older.shopping_list_id.value,
                shopping_list_name="Older",
                created_at=MORNING,
                source_order_count=1,
                pay_now=Money.of("1059.00"),
                cashback=Money.zero(),
                real_total=Money.of("1059.00"),
                data_as_of=MORNING,
                uses_stale_data=False,
                deadline=None,
                deadline_met=None,
                is_complete=True,
                proven_optimal=True,
            ),
        )
    )


def test_a_summary_carries_the_cashback_and_the_real_total() -> None:
    shopping_lists = InMemoryShoppingListRepository()
    buy_plans = InMemoryBuyPlanRepository()
    meliuz = CashbackRule("Kabum", "Méliuz", CashbackKind.PORTAL, Decimal(3), cap=Money.of("25.00"))
    a_saved_plan(shopping_lists, buy_plans, "Ryzen", 1, MORNING, cashback_rules=(meliuz,))

    result = ListPlansHandler(buy_plans, shopping_lists).handle(ListPlans())

    assert isinstance(result, Ok)
    (summary,) = result.value
    assert (summary.pay_now, summary.cashback, summary.real_total) == (
        Money.of("1059.00"),
        Money.of("25.00"),
        Money.of("1034.00"),
    )


def test_no_plans_gives_an_empty_list() -> None:
    result = ListPlansHandler(InMemoryBuyPlanRepository(), InMemoryShoppingListRepository()).handle(ListPlans())

    assert result == Ok(())


def test_a_plan_whose_list_is_missing_is_a_data_integrity_bug() -> None:
    orphan_lists = InMemoryShoppingListRepository()
    buy_plans = InMemoryBuyPlanRepository()
    a_saved_plan(orphan_lists, buy_plans, "Orphan", 1, MORNING)

    with pytest.raises(LookupError, match="missing shopping list"):
        ListPlansHandler(buy_plans, InMemoryShoppingListRepository()).handle(ListPlans())


def test_a_summary_shows_the_stale_flag_and_the_as_of_even_when_unknown() -> None:
    shopping_lists = InMemoryShoppingListRepository()
    buy_plans = InMemoryBuyPlanRepository()
    plan = a_saved_plan(shopping_lists, buy_plans, "Ryzen", 1, MORNING)
    yesterday = MORNING - timedelta(days=1)
    flagged = replace(plan, buy_plan_id=BuyPlanId.new(), data_as_of=yesterday, uses_stale_data=True)
    before_the_migration = replace(plan, buy_plan_id=BuyPlanId.new(), data_as_of=None)
    buy_plans.add(flagged)
    buy_plans.add(before_the_migration)

    result = ListPlansHandler(buy_plans, shopping_lists).handle(ListPlans())

    assert isinstance(result, Ok)
    assert {summary.buy_plan_id: (summary.data_as_of, summary.uses_stale_data) for summary in result.value} == {
        plan.buy_plan_id.value: (MORNING, False),
        flagged.buy_plan_id.value: (yesterday, True),
        before_the_migration.buy_plan_id.value: (None, False),
    }


def test_a_summary_shows_the_deadline_and_whether_it_is_met() -> None:
    shopping_lists = InMemoryShoppingListRepository()
    buy_plans = InMemoryBuyPlanRepository()
    plan = a_saved_plan(shopping_lists, buy_plans, "Ryzen", 1, MORNING)
    [order] = plan.source_orders
    [item] = order.items
    arrival = date(2027, 1, 18)
    dated = replace(plan, source_orders=(replace(order, items=(replace(item, expected_arrival=arrival),)),))
    met = replace(dated, buy_plan_id=BuyPlanId.new(), deadline=arrival)
    missed = replace(dated, buy_plan_id=BuyPlanId.new(), deadline=date(2027, 1, 15))
    buy_plans.add(met)
    buy_plans.add(missed)

    result = ListPlansHandler(buy_plans, shopping_lists).handle(ListPlans())

    assert isinstance(result, Ok)
    assert {summary.buy_plan_id: (summary.deadline, summary.deadline_met) for summary in result.value} == {
        plan.buy_plan_id.value: (None, None),
        met.buy_plan_id.value: (arrival, True),
        missed.buy_plan_id.value: (date(2027, 1, 15), False),
    }


def test_a_summary_shows_whether_the_plan_is_complete_and_proven() -> None:
    shopping_lists = InMemoryShoppingListRepository()
    buy_plans = InMemoryBuyPlanRepository()
    plan = a_saved_plan(shopping_lists, buy_plans, "Ryzen", 1, MORNING)
    ssd = UnfulfillableLine(2, "SSD", Quantity(1), UnfulfillableReason.NO_OFFERS, ())
    incomplete = replace(plan, buy_plan_id=BuyPlanId.new(), unfulfillable_lines=(ssd,), proven_optimal=False)
    before_the_migration = replace(plan, buy_plan_id=BuyPlanId.new(), proven_optimal=None)
    nothing_bought = replace(incomplete, buy_plan_id=BuyPlanId.new(), source_orders=(), data_as_of=None)
    for each in (incomplete, before_the_migration, nothing_bought):
        buy_plans.add(each)

    result = ListPlansHandler(buy_plans, shopping_lists).handle(ListPlans())

    assert isinstance(result, Ok)
    assert {each.buy_plan_id: (each.is_complete, each.proven_optimal) for each in result.value} == {
        plan.buy_plan_id.value: (True, True),
        incomplete.buy_plan_id.value: (False, False),
        before_the_migration.buy_plan_id.value: (True, None),
        nothing_bought.buy_plan_id.value: (False, False),
    }
    [empty] = [each for each in result.value if each.buy_plan_id == nothing_bought.buy_plan_id.value]
    assert (empty.source_order_count, empty.real_total) == (0, Money.zero())
