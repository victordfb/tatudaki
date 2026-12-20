import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from cava.core.planning.domain.offer import OfferId
from cava.core.planning.domain.plan_problem import PlanProblem, PlanSolution
from cava.core.planning.domain.shopping_list import ShoppingList, ShoppingListId
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, ProductId, Quantity
from cava.core.shared_kernel.money import Money


@dataclass(frozen=True, slots=True)
class BuyPlanId:
    value: uuid.UUID

    @classmethod
    def new(cls) -> BuyPlanId:
        return cls(uuid.uuid7())


@dataclass(frozen=True, slots=True)
class PlannedItem:
    line_number: int
    line_label: str
    product_id: ProductId
    offer_id: OfferId
    payment_method: PaymentMethod
    quantity: Quantity
    unit_price: Money
    refs: tuple[str, ...]

    @property
    def subtotal(self) -> Money:
        return self.unit_price * self.quantity.units


@dataclass(frozen=True, slots=True)
class SourceOrder:
    """One placed order per order group, paid with one payment method; shipping charged once (BR-BP-6, BR-BP-7)."""

    order_group: OrderGroup
    items: tuple[PlannedItem, ...]
    shipping: Money

    def __post_init__(self) -> None:
        if not self.items:
            raise ValueError(f"the order at {self.order_group.display_name} has no items")
        methods = {item.payment_method for item in self.items}
        if len(methods) > 1:
            raise ValueError(
                f"the order at {self.order_group.display_name} mixes payment methods "
                f"{sorted(method.value for method in methods)} (BR-BP-7)"
            )

    @property
    def payment_method(self) -> PaymentMethod:
        return self.items[0].payment_method

    @property
    def subtotal(self) -> Money:
        return Money.total(item.subtotal for item in self.items)

    @property
    def total(self) -> Money:
        return self.subtotal + self.shipping


@dataclass(frozen=True, slots=True)
class BuyPlan:
    buy_plan_id: BuyPlanId
    shopping_list_id: ShoppingListId
    created_at: datetime
    source_orders: tuple[SourceOrder, ...]

    def __post_init__(self) -> None:
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError(f"the buy plan was created at a naive datetime {self.created_at.isoformat()}")

    @property
    def pay_now(self) -> Money:
        """What leaves the account at checkout: items plus shipping (BR-BP-15, before discounts)."""
        return Money.total(order.total for order in self.source_orders)

    @classmethod
    def from_solution(
        cls,
        buy_plan_id: BuyPlanId,
        shopping_list: ShoppingList,
        problem: PlanProblem,
        solution: PlanSolution,
        created_at: datetime,
    ) -> BuyPlan:
        """Builds the plan in exact Decimal from a solver solution, re-checking it against the problem."""
        items_by_group: defaultdict[OrderGroup, list[PlannedItem]] = defaultdict(list)
        units_by_line: defaultdict[int, int] = defaultdict(int)
        units_by_offer: defaultdict[OfferId, int] = defaultdict(int)
        lines_by_number = {line.line_number: line for line in shopping_list.lines}
        offers_by_id = {offer.offer_id: offer for offer in problem.offers}
        for allocation in solution.allocations:
            line = lines_by_number.get(allocation.line_number)
            if line is None:
                raise ValueError(f"the solution references an unknown line {allocation.line_number}")
            offer = offers_by_id.get(allocation.offer_id)
            if offer is None:
                raise ValueError(f"the solution references an unknown offer {allocation.offer_id.value}")
            unit_price = offer.unit_price_for(allocation.payment_method)
            if unit_price is None:
                raise ValueError(f"offer {offer.offer_id.value} has no {allocation.payment_method} price")
            units_by_line[line.line_number] += allocation.units.units
            units_by_offer[offer.offer_id] += allocation.units.units
            items_by_group[offer.order_group].append(
                PlannedItem(
                    line_number=line.line_number,
                    line_label=line.label,
                    product_id=offer.product_id,
                    offer_id=offer.offer_id,
                    payment_method=allocation.payment_method,
                    quantity=allocation.units,
                    unit_price=unit_price,
                    refs=line.refs,
                )
            )

        for line in shopping_list.lines:
            if units_by_line[line.line_number] < line.quantity.units:
                raise ValueError(
                    f"line {line.line_number} needs {line.quantity.units} units, "
                    f"the solution covers {units_by_line[line.line_number]} (BR-BP-1)"
                )
        for offer_id, units in units_by_offer.items():
            available_units = offers_by_id[offer_id].available_units
            if available_units is not None and units > available_units:
                raise ValueError(
                    f"offer {offer_id.value} allows {available_units} units, the solution takes {units} (BR-BP-3)"
                )
        for group, items in items_by_group.items():
            methods = sorted({item.payment_method.value for item in items})
            if len(methods) > 1:
                raise ValueError(f"the solution pays the order at {group.display_name} with {methods} (BR-BP-7)")

        source_orders = tuple(
            SourceOrder(
                order_group=group,
                items=tuple(
                    sorted(
                        items_by_group[group],
                        key=lambda item: (item.line_number, item.offer_id, item.payment_method.value),
                    )
                ),
                shipping=problem.shipping_fee_for(group),
            )
            for group in sorted(items_by_group, key=lambda group: group.sort_key)
        )
        return cls(
            buy_plan_id=buy_plan_id,
            shopping_list_id=shopping_list.shopping_list_id,
            created_at=created_at,
            source_orders=source_orders,
        )
