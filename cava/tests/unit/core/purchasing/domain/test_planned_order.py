import uuid
from datetime import timedelta

from cava.core.purchasing.domain.planned_order import PlannedOrder, match_recorded
from cava.core.purchasing.domain.purchase import PurchasedItem
from tests.purchasing_world import NOW, a_planned_order, a_purchase

PLAN = uuid.uuid7()
OLDER_PLAN = uuid.uuid7()
RYZEN = (PurchasedItem("ryzen", 1, 1),)
SSD = (PurchasedItem("ssd", 2, 2),)


def purchase_of(plan: uuid.UUID, order: PlannedOrder, minutes: int = 0, **changes: object):  # type: ignore[no-untyped-def]
    return a_purchase(
        plan_id=plan,
        order_number=order.order_number,
        source=order.source,
        seller=order.seller,
        planned_total=str(order.total.amount),
        items=order.items,
        recorded_at=NOW + timedelta(minutes=minutes),
        **changes,  # type: ignore[arg-type]
    )


def test_a_purchase_of_the_plan_records_its_own_order() -> None:
    orders = [a_planned_order(1, items=RYZEN), a_planned_order(2, source="Pichau", total="900.00", items=SSD)]
    purchase = purchase_of(PLAN, orders[1])

    assert match_recorded(PLAN, orders, [purchase]) == {2: purchase}


def test_a_purchase_of_an_older_plan_records_an_equal_order_of_this_one() -> None:
    carried = a_planned_order(1, items=RYZEN)
    orders = [carried, a_planned_order(2, source="Pichau", total="900.00", items=SSD)]
    purchase = purchase_of(OLDER_PLAN, carried)

    assert match_recorded(PLAN, orders, [purchase]) == {1: purchase}


def test_an_older_order_that_changed_is_not_recorded_in_the_new_plan() -> None:
    old = a_planned_order(1, items=RYZEN, total="4196.70")
    orders = [a_planned_order(1, items=RYZEN, total="4100.00")]

    assert match_recorded(PLAN, orders, [purchase_of(OLDER_PLAN, old)]) == {}


def test_the_group_the_items_and_the_total_are_all_compared() -> None:
    old = a_planned_order(1, items=RYZEN, seller="Loja")

    different_seller = a_planned_order(1, items=RYZEN, seller=None)
    different_items = a_planned_order(1, items=SSD, seller="Loja")
    different_source = a_planned_order(1, items=RYZEN, seller="Loja", source="Pichau")
    purchase = purchase_of(OLDER_PLAN, old)

    for order in (different_seller, different_items, different_source):
        assert match_recorded(PLAN, [order], [purchase]) == {}
    assert match_recorded(PLAN, [old], [purchase]) == {1: purchase}


def test_each_purchase_matches_at_most_one_order_and_the_oldest_purchase_goes_first() -> None:
    twin_a, twin_b = a_planned_order(1, items=RYZEN), a_planned_order(2, items=RYZEN)
    first = purchase_of(OLDER_PLAN, twin_a, minutes=0)

    matched = match_recorded(PLAN, [twin_a, twin_b], [first])

    assert matched == {1: first}  # the second equal order stays recordable


def test_two_purchases_of_equal_orders_take_one_order_each() -> None:
    twin_a, twin_b = a_planned_order(1, items=RYZEN), a_planned_order(2, items=RYZEN)
    first = purchase_of(OLDER_PLAN, twin_a, minutes=0)
    second = purchase_of(uuid.uuid7(), twin_b, minutes=5)

    assert match_recorded(PLAN, [twin_a, twin_b], [second, first]) == {1: first, 2: second}


def test_a_purchase_of_this_plan_wins_over_a_carried_one_for_its_own_order() -> None:
    order = a_planned_order(1, items=RYZEN)
    own = purchase_of(PLAN, order, minutes=10)
    carried = purchase_of(OLDER_PLAN, order, minutes=0)

    matched = match_recorded(PLAN, [order, a_planned_order(2, items=RYZEN)], [carried, own])

    assert matched[1] == own
    assert matched[2] == carried


def test_nothing_recorded_matches_nothing() -> None:
    assert match_recorded(PLAN, [a_planned_order(1)], []) == {}
    assert match_recorded(PLAN, [], [purchase_of(PLAN, a_planned_order(1))]) == {}
