from dataclasses import replace
from datetime import date

from cava.core.planning.domain.buy_plan import BuyPlanId
from cava.core.planning.domain.plan_problem import UnfulfillableLine, UnfulfillableReason
from cava.core.planning.domain.remaining_demand import PartlyRecordedLines, assembled_plan, remaining_list
from cava.core.planning.domain.shopping_list import (
    LineDraft,
    LineRejection,
    ShoppingList,
    ShoppingListId,
    UsefulExtraDraft,
)
from cava.core.planning.domain.values import OrderGroup, PlanningMode, Quantity
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from tests.purchasing_world import NOW, a_buy_plan, a_planned_item, a_source_order, an_extra, sao_paulo

KABUM, PICHAU = OrderGroup("Kabum"), OrderGroup("Pichau")


def a_list(*drafts: LineDraft, extras: tuple[UsefulExtraDraft, ...] = (), deadline: date | None = None) -> ShoppingList:
    created = ShoppingList.create(
        ShoppingListId.new(), "Upgrade", PlanningMode.PURCHASE, drafts, sao_paulo(1), extras, deadline
    )
    assert isinstance(created, Ok)
    return created.value


THREE_LINES = (
    LineDraft("CPU", 1, ("cpu",), False, ("r-cpu",)),
    LineDraft("RAM", 4, ("ram",), True, ("r-ram",), extra_units_cap=2),
    LineDraft("SSD", 2, ("ssd",), False, ("r-ssd",)),
)


def test_nothing_is_left_when_every_line_is_bought_in_full() -> None:
    shopping_list = a_list(THREE_LINES[0])
    order = a_source_order(KABUM, a_planned_item(1, "cpu-1", "cpu", 1, "1000.00"))

    assert remaining_list(shopping_list, [order]) is None


def test_the_lines_with_units_left_are_renumbered_and_keep_their_attributes() -> None:
    shopping_list = a_list(*THREE_LINES)
    order = a_source_order(KABUM, a_planned_item(1, "cpu-1", "cpu", 1, "1000.00"))

    remaining = remaining_list(shopping_list, [order])

    assert remaining is not None
    lines = remaining.shopping_list.lines
    assert [(line.line_number, line.label, line.quantity.units) for line in lines] == [(1, "RAM", 4), (2, "SSD", 2)]
    assert (lines[0].used_allowed, lines[0].refs, lines[0].extra_units_cap) == (True, ("r-ram",), 2)
    assert remaining.original_line_numbers == (2, 3)
    assert (remaining.original_number(1), remaining.original_number(2)) == (2, 3)
    assert remaining.shopping_list.shopping_list_id == shopping_list.shopping_list_id
    assert remaining.shopping_list.deadline == shopping_list.deadline


def test_a_line_bought_in_part_stays_for_what_is_left() -> None:
    shopping_list = a_list(*THREE_LINES)
    order = a_source_order(PICHAU, a_planned_item(2, "ram-1", "ram", 3, "300.00"))

    remaining = remaining_list(shopping_list, [order])

    assert remaining is not None
    assert [(line.label, line.quantity.units) for line in remaining.shopping_list.lines] == [
        ("CPU", 1),
        ("RAM", 1),
        ("SSD", 2),
    ]
    assert remaining.original_line_numbers == (1, 2, 3)


def test_units_of_several_recorded_orders_add_up() -> None:
    shopping_list = a_list(THREE_LINES[1])
    orders = [
        a_source_order(KABUM, a_planned_item(1, "ram-1", "ram", 1, "300.00")),
        a_source_order(PICHAU, a_planned_item(1, "ram-2", "ram", 3, "300.00")),
    ]

    assert remaining_list(shopping_list, orders) is None


def test_extra_units_of_a_line_lower_its_cap_and_never_count_against_the_need() -> None:
    shopping_list = a_list(THREE_LINES[1])
    order = a_source_order(
        KABUM,
        a_planned_item(1, "ram-1", "ram", 3, "300.00"),
        extras=(an_extra(1, "ram-1", "ram", 2, "300.00", label="RAM"),),
    )

    remaining = remaining_list(shopping_list, [order])

    assert remaining is not None
    [line] = remaining.shopping_list.lines
    assert (line.quantity.units, line.extra_units_cap) == (1, 0)  # cap 2 minus 2 extra units bought


def test_the_cap_never_goes_below_zero() -> None:
    shopping_list = a_list(THREE_LINES[1])
    order = a_source_order(
        KABUM,
        a_planned_item(1, "ram-1", "ram", 1, "300.00"),
        extras=(an_extra(1, "ram-1", "ram", 5, "300.00", label="RAM"),),
    )

    remaining = remaining_list(shopping_list, [order])

    assert remaining is not None
    assert remaining.shopping_list.lines[0].extra_units_cap == 0


def test_a_useful_extra_bought_by_a_recorded_order_is_not_offered_again() -> None:
    shopping_list = a_list(
        THREE_LINES[0],
        THREE_LINES[2],
        extras=(UsefulExtraDraft("Pasta térmica", ("paste",)), UsefulExtraDraft("Cabo", ("cable",))),
    )
    order = a_source_order(
        KABUM,
        a_planned_item(1, "cpu-1", "cpu", 1, "1000.00"),
        extras=(an_extra(None, "paste-1", "paste", 1, "20.00", label="Pasta térmica"),),
    )

    remaining = remaining_list(shopping_list, [order])

    assert remaining is not None
    assert [extra.label for extra in remaining.shopping_list.useful_extras] == ["Cabo"]


def test_a_rejected_line_stays_rejected_in_the_derived_list() -> None:
    shopping_list = a_list(
        THREE_LINES[0], LineDraft("???", 1, (), False, ("r-x",), rejection=LineRejection.NO_USABLE_IDENTIFIER)
    )
    order = a_source_order(KABUM, a_planned_item(1, "cpu-1", "cpu", 1, "1000.00"))

    remaining = remaining_list(shopping_list, [order])

    assert remaining is not None
    [line] = remaining.shopping_list.lines
    assert (line.label, line.rejection, line.line_number) == ("???", LineRejection.NO_USABLE_IDENTIFIER, 1)
    assert remaining.original_line_numbers == (2,)


def test_the_derived_list_is_not_the_saved_one() -> None:
    shopping_list = a_list(*THREE_LINES)
    order = a_source_order(KABUM, a_planned_item(1, "cpu-1", "cpu", 1, "1000.00"))

    remaining = remaining_list(shopping_list, [order])

    assert remaining is not None
    assert len(shopping_list.lines) == 3
    assert [line.line_number for line in shopping_list.lines] == [1, 2, 3]


def assembled(shopping_list: ShoppingList, fixed_orders, fixed_plans, new_plan):  # type: ignore[no-untyped-def]
    remaining = remaining_list(shopping_list, fixed_orders)
    assert remaining is not None
    return remaining, assembled_plan(BuyPlanId.new(), shopping_list, remaining, fixed_orders, fixed_plans, new_plan)


def test_the_new_orders_are_mapped_back_to_the_original_line_numbers_after_the_fixed_ones() -> None:
    shopping_list = a_list(*THREE_LINES)
    fixed = a_source_order(KABUM, a_planned_item(1, "cpu-1", "cpu", 1, "1000.00"), shipping="30.00")
    fixed_plan = a_buy_plan(shopping_list.shopping_list_id, sao_paulo(21), fixed, data_as_of=sao_paulo(21, 8))
    remaining = remaining_list(shopping_list, [fixed])
    assert remaining is not None
    new_order = a_source_order(
        PICHAU,
        a_planned_item(1, "ram-1", "ram", 4, "250.00"),
        a_planned_item(2, "ssd-1", "ssd", 2, "400.00"),
        extras=(an_extra(1, "ram-1", "ram", 1, "250.00", label="RAM"), an_extra(None, "paste", "paste", 1, "9.00")),
        shipping="20.00",
    )
    new_plan = a_buy_plan(shopping_list.shopping_list_id, sao_paulo(28), new_order, data_as_of=sao_paulo(28, 9))

    result = assembled_plan(BuyPlanId.new(), shopping_list, remaining, [fixed], [fixed_plan], new_plan)

    assert isinstance(result, Ok)
    plan = result.value
    assert plan.source_orders[0] == fixed
    carried_items = plan.source_orders[1].items
    assert [item.line_number for item in carried_items] == [2, 3]
    assert [extra.line_number for extra in plan.source_orders[1].extras] == [2, None]
    assert plan.shopping_list_id == shopping_list.shopping_list_id
    assert plan.created_at == new_plan.created_at
    assert plan.pay_now == fixed.total + new_order.total
    assert (plan.single_store, plan.cheapest_per_item_total) == (None, None)
    assert plan.deadline == shopping_list.deadline


def test_the_unfulfillable_lines_of_the_new_solve_are_mapped_back_and_sorted() -> None:
    shopping_list = a_list(*THREE_LINES)
    fixed = a_source_order(KABUM, a_planned_item(1, "cpu-1", "cpu", 1, "1000.00"))
    remaining = remaining_list(shopping_list, [fixed])
    assert remaining is not None
    unfulfillable = tuple(
        UnfulfillableLine(number, label, Quantity(2), UnfulfillableReason.NO_OFFERS, ("r",))
        for number, label in ((2, "SSD"), (1, "RAM"))
    )
    new_plan = a_buy_plan(shopping_list.shopping_list_id, NOW, unfulfillable=unfulfillable)

    result = assembled_plan(BuyPlanId.new(), shopping_list, remaining, [fixed], [], new_plan)

    assert isinstance(result, Ok)
    assert [(line.line_number, line.label) for line in result.value.unfulfillable_lines] == [(2, "RAM"), (3, "SSD")]
    assert not result.value.is_complete


def test_a_line_bought_in_part_whose_rest_cannot_be_bought_fails_with_a_reason() -> None:
    shopping_list = a_list(*THREE_LINES)
    fixed = a_source_order(PICHAU, a_planned_item(2, "ram-1", "ram", 3, "300.00"))
    remaining = remaining_list(shopping_list, [fixed])
    assert remaining is not None
    ram_left = UnfulfillableLine(2, "RAM", Quantity(1), UnfulfillableReason.NO_OFFERS, ("r-ram",))
    new_plan = a_buy_plan(shopping_list.shopping_list_id, NOW, unfulfillable=(ram_left,))

    result = assembled_plan(BuyPlanId.new(), shopping_list, remaining, [fixed], [], new_plan)

    assert result == Err(PartlyRecordedLines((2,)))
    assert "lines 2 are partly recorded" in PartlyRecordedLines((2,)).reason


def test_the_data_age_is_the_oldest_of_the_new_solve_and_of_the_plans_of_the_fixed_orders() -> None:
    shopping_list = a_list(*THREE_LINES)
    fixed = a_source_order(KABUM, a_planned_item(1, "cpu-1", "cpu", 1, "1000.00"))
    older = a_buy_plan(shopping_list.shopping_list_id, sao_paulo(21), fixed, data_as_of=sao_paulo(20, 7))
    newer = a_buy_plan(shopping_list.shopping_list_id, sao_paulo(22), fixed, data_as_of=sao_paulo(22, 7))
    remaining = remaining_list(shopping_list, [fixed])
    assert remaining is not None
    new_order = a_source_order(
        PICHAU, a_planned_item(1, "ram-1", "ram", 4, "250.00"), a_planned_item(2, "s", "ssd", 2, "4.00")
    )
    new_plan = a_buy_plan(shopping_list.shopping_list_id, sao_paulo(28), new_order, data_as_of=sao_paulo(28, 9))

    result = assembled_plan(BuyPlanId.new(), shopping_list, remaining, [fixed], [newer, older], new_plan)

    assert isinstance(result, Ok)
    assert result.value.data_as_of == sao_paulo(20, 7)
    assert result.value.uses_stale_data is False


def test_the_plan_is_stale_when_any_of_its_parts_is() -> None:
    shopping_list = a_list(*THREE_LINES)
    fixed = a_source_order(KABUM, a_planned_item(1, "cpu-1", "cpu", 1, "1000.00"))
    stale = a_buy_plan(
        shopping_list.shopping_list_id, sao_paulo(21), fixed, data_as_of=sao_paulo(19), uses_stale_data=True
    )
    remaining = remaining_list(shopping_list, [fixed])
    assert remaining is not None
    new_order = a_source_order(
        PICHAU, a_planned_item(1, "ram-1", "ram", 4, "250.00"), a_planned_item(2, "s", "ssd", 2, "4.00")
    )
    fresh = a_buy_plan(shopping_list.shopping_list_id, sao_paulo(28), new_order, data_as_of=sao_paulo(28, 9))

    result = assembled_plan(BuyPlanId.new(), shopping_list, remaining, [fixed], [stale], fresh)

    assert isinstance(result, Ok)
    assert result.value.uses_stale_data is True


def test_proven_optimal_and_review_count_come_from_the_new_solve() -> None:
    shopping_list = a_list(*THREE_LINES)
    fixed = a_source_order(KABUM, a_planned_item(1, "cpu-1", "cpu", 1, "1000.00"))
    remaining = remaining_list(shopping_list, [fixed])
    assert remaining is not None
    new_order = a_source_order(
        PICHAU, a_planned_item(1, "ram-1", "ram", 4, "250.00"), a_planned_item(2, "s", "ssd", 2, "4.00")
    )
    new_plan = replace(
        a_buy_plan(shopping_list.shopping_list_id, sao_paulo(28), new_order),
        proven_optimal=False,
        listings_awaiting_review=3,
    )

    result = assembled_plan(BuyPlanId.new(), shopping_list, remaining, [fixed], [], new_plan)

    assert isinstance(result, Ok)
    assert (result.value.proven_optimal, result.value.listings_awaiting_review) == (False, 3)
    assert result.value.data_as_of is None
    assert result.value.pay_now == Money.of("1000.00") + new_order.total
