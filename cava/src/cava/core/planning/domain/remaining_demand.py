from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC

from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId, ExtraItem, PlannedItem, SourceOrder
from cava.core.planning.domain.plan_problem import UnfulfillableLine
from cava.core.planning.domain.shopping_list import Line, ShoppingList, UsefulExtra
from cava.core.planning.domain.values import Quantity
from cava.core.shared_kernel.result import Err, Ok, Result


@dataclass(frozen=True, slots=True)
class RemainingList:
    """What is still to buy of a shopping list, as a list of its own that is never saved (Q51 D10).

    Its lines are renumbered 1..n; `original_line_numbers[n - 1]` is the number the saved list gives line n.
    """

    shopping_list: ShoppingList
    original_line_numbers: tuple[int, ...]

    def original_number(self, line_number: int) -> int:
        return self.original_line_numbers[line_number - 1]


@dataclass(frozen=True, slots=True)
class PartlyRecordedLines:
    """Lines that a recorded order buys in part and that the rest of the plan cannot complete (BR-BP-23)."""

    line_numbers: tuple[int, ...]

    @property
    def reason(self) -> str:
        numbers = ", ".join(str(number) for number in self.line_numbers)
        return f"the lines {numbers} are partly recorded and the rest of them cannot be bought now"


def remaining_list(shopping_list: ShoppingList, fixed_orders: Sequence[SourceOrder]) -> RemainingList | None:
    """The lines with units left after the fixed orders, each for what is left; None when nothing is left.

    Only needed units count against a line's quantity; a line's extra units used by a fixed order lower its cap, and a
    useful extra bought by a fixed order is not offered again, matched by label (Q51 D10).
    """
    needed_units: Counter[int] = Counter()
    extra_units: Counter[int] = Counter()
    bought_extra_labels: set[str] = set()
    for order in fixed_orders:
        for item in order.items:
            needed_units[item.line_number] += item.quantity.units
        for extra in order.extras:
            if extra.line_number is None:
                bought_extra_labels.add(extra.label)
            else:
                extra_units[extra.line_number] += extra.quantity.units
    lines: list[Line] = []
    original_numbers: list[int] = []
    for line in shopping_list.lines:
        remaining = line.quantity.units - needed_units[line.line_number]
        if remaining < 1:
            continue
        original_numbers.append(line.line_number)
        lines.append(
            replace(
                line,
                line_number=len(lines) + 1,
                quantity=Quantity(remaining),
                extra_units_cap=max(0, line.extra_units_cap - extra_units[line.line_number]),
            )
        )
    if not lines:
        return None
    useful_extras = tuple(
        extra for extra in shopping_list.useful_extras if _is_still_wanted(extra, bought_extra_labels)
    )
    derived = ShoppingList(
        shopping_list.shopping_list_id,
        shopping_list.name,
        shopping_list.mode,
        tuple(lines),
        shopping_list.created_at,
        useful_extras,
        shopping_list.deadline,
    )
    return RemainingList(derived, tuple(original_numbers))


def assembled_plan(
    buy_plan_id: BuyPlanId,
    shopping_list: ShoppingList,
    remaining: RemainingList,
    fixed_orders: Sequence[SourceOrder],
    fixed_plans: Sequence[BuyPlan],
    new_plan: BuyPlan,
) -> Result[BuyPlan, PartlyRecordedLines]:
    """The fixed orders first, exactly as recorded, then the new ones with their lines mapped back to the saved
    list's numbers. The totals count both; the baselines are n/a once something is fixed (Q51 D10, D21)."""
    new_orders = tuple(_with_original_numbers(order, remaining) for order in new_plan.source_orders)
    unfulfillable = tuple(
        replace(line, line_number=remaining.original_number(line.line_number)) for line in new_plan.unfulfillable_lines
    )
    bought_lines = {item.line_number for order in fixed_orders for item in order.items}
    partly_recorded = sorted(line.line_number for line in unfulfillable if line.line_number in bought_lines)
    if partly_recorded:
        return Err(PartlyRecordedLines(tuple(partly_recorded)))
    seen_at = [plan.data_as_of for plan in (*fixed_plans, new_plan) if plan.data_as_of is not None]
    return Ok(
        BuyPlan(
            buy_plan_id=buy_plan_id,
            shopping_list_id=shopping_list.shopping_list_id,
            created_at=new_plan.created_at,
            source_orders=(*fixed_orders, *new_orders),
            data_as_of=min(seen_at, key=lambda instant: instant.astimezone(UTC), default=None),
            uses_stale_data=any(plan.uses_stale_data for plan in (*fixed_plans, new_plan)),
            deadline=shopping_list.deadline,
            unfulfillable_lines=_sorted(unfulfillable),
            proven_optimal=new_plan.proven_optimal,
            single_store=None,
            cheapest_per_item_total=None,
            listings_awaiting_review=new_plan.listings_awaiting_review,
            refresh_failed_sources=new_plan.refresh_failed_sources,
        )
    )


def _is_still_wanted(extra: UsefulExtra, bought_labels: set[str]) -> bool:
    return extra.label not in bought_labels


def _sorted(lines: tuple[UnfulfillableLine, ...]) -> tuple[UnfulfillableLine, ...]:
    return tuple(sorted(lines, key=lambda line: line.line_number))


def _with_original_numbers(order: SourceOrder, remaining: RemainingList) -> SourceOrder:
    return replace(
        order,
        items=tuple(_item_with_original_number(item, remaining) for item in order.items),
        extras=tuple(_extra_with_original_number(extra, remaining) for extra in order.extras),
    )


def _item_with_original_number(item: PlannedItem, remaining: RemainingList) -> PlannedItem:
    return replace(item, line_number=remaining.original_number(item.line_number))


def _extra_with_original_number(extra: ExtraItem, remaining: RemainingList) -> ExtraItem:
    if extra.line_number is None:
        return extra
    return replace(extra, line_number=remaining.original_number(extra.line_number))
