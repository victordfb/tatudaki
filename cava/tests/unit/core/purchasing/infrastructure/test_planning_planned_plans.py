import uuid

from cava.core.planning.domain.buy_plan import BuyPlanId
from cava.core.planning.domain.shopping_list import LineDraft
from cava.core.planning.domain.values import OrderGroup, PlanningMode
from cava.core.planning.infrastructure.in_memory import InMemoryBuyPlanRepository, InMemoryShoppingListRepository
from cava.core.purchasing.application.ports.planned_plans import PlannedList
from cava.core.purchasing.domain.planned_order import PlannedOrder
from cava.core.purchasing.domain.purchase import PurchasedItem
from cava.core.purchasing.infrastructure.planning_planned_plans import PlanningPlannedPlans
from cava.core.shared_kernel.money import Money
from tests.purchasing_world import (
    a_buy_plan,
    a_planned_item,
    a_shopping_list,
    a_source_order,
    an_extra,
    sao_paulo,
)

KABUM, PICHAU = OrderGroup("Kabum"), OrderGroup("Pichau", "Loja X")


class World:
    def __init__(self, **list_changes: object) -> None:
        self.shopping_lists = InMemoryShoppingListRepository()
        self.buy_plans = InMemoryBuyPlanRepository()
        self.shopping_list = a_shopping_list(**list_changes)  # type: ignore[arg-type]
        self.shopping_lists.add(self.shopping_list)
        self.planned = PlanningPlannedPlans(self.buy_plans, self.shopping_lists)
        self.list_id = self.shopping_list.shopping_list_id

    def plan(self, day: int, *orders, plan_id: BuyPlanId | None = None):  # type: ignore[no-untyped-def]
        buy_plan = a_buy_plan(self.list_id, sao_paulo(day), *orders, buy_plan_id=plan_id)
        self.buy_plans.add(buy_plan)
        return buy_plan


def an_order(code_discount: str = "100.00"):  # type: ignore[no-untyped-def]
    return a_source_order(
        KABUM,
        a_planned_item(1, "kabum-cpu", "cpu", 2, "1000.00"),
        shipping="30.00",
        coupons=(("TATU10", code_discount),),
    )


def test_the_versions_are_the_positions_among_the_plans_of_the_list_oldest_first() -> None:
    world = World()
    second = world.plan(22, an_order())
    first = world.plan(21, an_order())
    third = world.plan(23, an_order())

    plans = world.planned.plans_of(world.list_id.value)

    assert [(plan.plan_id, plan.version) for plan in plans] == [
        (first.buy_plan_id.value, 1),
        (second.buy_plan_id.value, 2),
        (third.buy_plan_id.value, 3),
    ]
    assert [plan.created_at for plan in plans] == [sao_paulo(21), sao_paulo(22), sao_paulo(23)]


def test_plans_created_at_the_same_instant_are_ordered_by_id() -> None:
    world = World()
    low, high = BuyPlanId(uuid.UUID(int=1)), BuyPlanId(uuid.UUID(int=2))
    world.plan(21, an_order(), plan_id=high)
    world.plan(21, an_order(), plan_id=low)

    plans = world.planned.plans_of(world.list_id.value)

    assert [plan.plan_id for plan in plans] == [low.value, high.value]


def test_the_plans_of_other_lists_are_not_counted() -> None:
    world = World()
    world.plan(21, an_order())
    other = a_shopping_list(name="Other")
    world.shopping_lists.add(other)
    world.buy_plans.add(a_buy_plan(other.shopping_list_id, sao_paulo(20), an_order()))
    mine = world.plan(22, an_order())

    found = world.planned.find(mine.buy_plan_id.value)

    assert found is not None
    assert (found.version, found.shopping_list_id) == (2, world.list_id.value)
    assert [plan.version for plan in world.planned.plans_of(other.shopping_list_id.value)] == [1]


def test_a_plan_is_found_by_id_with_its_version_and_an_unknown_one_is_not() -> None:
    world = World()
    world.plan(21, an_order())
    latest = world.plan(22, an_order())

    found = world.planned.find(latest.buy_plan_id.value)

    assert found is not None
    assert found.version == 2
    assert world.planned.find(uuid.uuid7()) is None
    assert world.planned.plans_of(uuid.uuid7()) == ()


def test_an_order_is_seen_with_its_group_total_shipping_coupons_and_items() -> None:
    world = World()
    order = a_source_order(
        PICHAU,
        a_planned_item(1, "pichau-cpu", "cpu", 2, "1000.00"),
        a_planned_item(2, "pichau-ram", "ram", 1, "300.00"),
        extras=(an_extra(2, "pichau-ram", "ram", 1, "300.00"), an_extra(None, "pichau-paste", "paste", 1, "20.00")),
        shipping="0.00",
        coupons=(("TATU10", "100.00"), ("PICH5", "50.00")),
        free_shipping_coupon=None,
    )
    world.plan(21, a_source_order(KABUM, a_planned_item(3, "kabum-ssd", "ssd", 1, "400.00"), shipping="25.00"), order)

    [plan] = world.planned.plans_of(world.list_id.value)

    first, second = plan.orders
    assert first == PlannedOrder(
        1, "Kabum", None, Money.of("425.00"), Money.of("25.00"), (PurchasedItem("kabum-ssd", 3, 1),), ()
    )
    assert (second.order_number, second.source, second.seller) == (2, "Pichau", "Loja X")
    assert second.total == order.total == Money.of("2470.00")
    assert second.shipping == Money.zero()
    assert second.items == (
        PurchasedItem("pichau-cpu", 1, 2),
        PurchasedItem("pichau-ram", 2, 1),
        PurchasedItem("pichau-ram", 2, 1),
        PurchasedItem("pichau-paste", None, 1),
    )
    assert second.coupon_codes == ("TATU10", "PICH5")
    assert plan.order(2) == second
    assert plan.order(3) is None


def test_the_free_shipping_code_follows_the_discount_codes() -> None:
    world = World()
    order = a_source_order(
        KABUM,
        a_planned_item(1, "kabum-cpu", "cpu", 1, "1000.00"),
        shipping="0.00",
        coupons=(("TATU10", "100.00"),),
        free_shipping_coupon="FRETE",
    )
    world.plan(21, order)

    [plan] = world.planned.plans_of(world.list_id.value)

    assert plan.orders[0].coupon_codes == ("TATU10", "FRETE")


def test_the_list_info_gives_the_name_the_mode_and_the_sorted_product_ids() -> None:
    world = World(
        name="Upgrade",
        drafts=(LineDraft("RAM", 1, ("ram", "ddr5"), False, ()), LineDraft("CPU", 1, ("cpu",), False, ())),
    )

    info = world.planned.list_info(world.list_id.value)

    assert info == PlannedList(world.list_id.value, "Upgrade", "purchase", ("cpu", "ddr5", "ram"))
    assert world.planned.list_info(uuid.uuid7()) is None


def test_a_quote_list_says_so() -> None:
    world = World(mode=PlanningMode.QUOTE)

    info = world.planned.list_info(world.list_id.value)

    assert info is not None
    assert info.mode == "quote"


def test_a_planned_plan_carries_whether_it_meets_its_deadline_and_whether_it_is_complete() -> None:
    from dataclasses import replace
    from datetime import date

    from cava.core.planning.domain.plan_problem import UnfulfillableLine, UnfulfillableReason
    from cava.core.planning.domain.values import Quantity

    world = World()
    plain = world.plan(20, an_order())
    late_item = replace(an_order().items[0], expected_arrival=date(2027, 2, 1))
    late = replace(
        a_buy_plan(world.list_id, sao_paulo(21), replace(an_order(), items=(late_item,))),
        deadline=date(2027, 1, 20),
        unfulfillable_lines=(UnfulfillableLine(2, "SSD", Quantity(1), UnfulfillableReason.NO_OFFERS, ()),),
    )
    world.buy_plans.add(late)

    first, second = world.planned.plans_of(world.list_id.value)

    assert (first.plan_id, first.deadline_met, first.is_complete) == (plain.buy_plan_id.value, None, True)
    assert (second.plan_id, second.deadline_met, second.is_complete) == (late.buy_plan_id.value, False, False)
