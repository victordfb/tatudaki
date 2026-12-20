import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from cava.core.planning.domain.coupon import Coupon, CouponCode
from cava.core.planning.domain.offer import Offer, OfferId
from cava.core.planning.domain.plan_problem import CouponUse, PlanProblem, PlanSolution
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
class AppliedCoupon:
    code: CouponCode
    discount: Money

    def __post_init__(self) -> None:
        if not self.discount.is_positive():
            raise ValueError(f"the applied coupon {self.code.value} needs a positive discount, got {self.discount}")


@dataclass(frozen=True, slots=True)
class SourceOrder:
    """One placed order per order group, paid with one payment method; shipping charged once; coupons never take the
    order below zero (BR-BP-6, BR-BP-7, BR-BP-10)."""

    order_group: OrderGroup
    items: tuple[PlannedItem, ...]
    shipping: Money
    coupons: tuple[AppliedCoupon, ...] = ()

    def __post_init__(self) -> None:
        if not self.items:
            raise ValueError(f"the order at {self.order_group.display_name} has no items")
        methods = {item.payment_method for item in self.items}
        if len(methods) > 1:
            raise ValueError(
                f"the order at {self.order_group.display_name} mixes payment methods "
                f"{sorted(method.value for method in methods)} (BR-BP-7)"
            )
        seen_codes: set[CouponCode] = set()
        for coupon in self.coupons:
            if coupon.code in seen_codes:
                raise ValueError(
                    f"the order at {self.order_group.display_name} applies coupon {coupon.code.value} twice"
                )
            seen_codes.add(coupon.code)
        if self.discount > self.subtotal:
            raise ValueError(
                f"the coupons of the order at {self.order_group.display_name} exceed its subtotal (BR-BP-10)"
            )

    @property
    def payment_method(self) -> PaymentMethod:
        return self.items[0].payment_method

    @property
    def subtotal(self) -> Money:
        return Money.total(item.subtotal for item in self.items)

    @property
    def discount(self) -> Money:
        return Money.total(coupon.discount for coupon in self.coupons)

    @property
    def total(self) -> Money:
        return self.subtotal + self.shipping - self.discount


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
        """What leaves the account at checkout: items plus shipping minus coupon discounts (BR-BP-15)."""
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
            if units_by_line[line.line_number] > line.quantity.units:
                raise ValueError(
                    f"line {line.line_number} needs {line.quantity.units} units, "
                    f"the solution buys {units_by_line[line.line_number]}; extra units are not planned yet (BR-BP-19)"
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
        coupons_by_group = _checked_coupons_by_group(problem, solution.coupon_uses, items_by_group)

        source_orders = tuple(
            SourceOrder(
                order_group=group,
                items=tuple(
                    sorted(
                        items_by_group[group],
                        key=lambda item: (item.line_number, item.offer_id, item.payment_method.value),
                    )
                ),
                shipping=problem.shipping_for(group, Money.total(item.subtotal for item in items_by_group[group])),
                coupons=_applied_coupons(problem, coupons_by_group.get(group, []), items_by_group[group], offers_by_id),
            )
            for group in sorted(items_by_group, key=lambda group: group.sort_key)
        )
        return cls(
            buy_plan_id=buy_plan_id,
            shopping_list_id=shopping_list.shopping_list_id,
            created_at=created_at,
            source_orders=source_orders,
        )


def _checked_coupons_by_group(
    problem: PlanProblem,
    coupon_uses: tuple[CouponUse, ...],
    items_by_group: dict[OrderGroup, list[PlannedItem]],
) -> dict[OrderGroup, list[Coupon]]:
    """Re-checks the solver's coupon choice: own placed order (BR-BP-9), stacking (BR-BP-11), single use (BR-DSC-9)."""
    coupons_by_group: defaultdict[OrderGroup, list[Coupon]] = defaultdict(list)
    uses_by_key: defaultdict[tuple[str, CouponCode], list[Coupon]] = defaultdict(list)
    for use in coupon_uses:
        group = use.order_group
        try:
            coupon = problem.coupon(group, use.code)
        except KeyError:
            raise ValueError(f"the solution uses unknown coupon {use.code.value} at {group.display_name}") from None
        if not items_by_group.get(group):
            raise ValueError(
                f"the solution uses coupon {use.code.value} at {group.display_name}, which has no order (BR-BP-9)"
            )
        coupons_by_group[group].append(coupon)
        uses_by_key[coupon.usage_key].append(coupon)
    for group, coupons in coupons_by_group.items():
        non_stackable_codes = sorted(coupon.code.value for coupon in coupons if not coupon.is_stackable)
        if len(non_stackable_codes) > 1:
            raise ValueError(f"the solution stacks {non_stackable_codes} at {group.display_name} (BR-BP-11)")
    for (source, code), uses in uses_by_key.items():
        if len(uses) > 1 and not uses[0].multi_use:
            raise ValueError(
                f"the solution uses single-use coupon {code.value} at {source} {len(uses)} times (BR-DSC-9)"
            )
    return coupons_by_group


def _applied_coupons(
    problem: PlanProblem,
    coupons: list[Coupon],
    items: list[PlannedItem],
    offers_by_id: dict[OfferId, Offer],
) -> tuple[AppliedCoupon, ...]:
    """Exact discounts per order: non-stackable first, then by code, each clamped to what remains (BR-BP-10, BR-DSC-15).

    Shipping is never discounted, so the clamp is the paid items subtotal.
    """
    remaining = Money.total(item.subtotal for item in items)
    applied_coupons: list[AppliedCoupon] = []
    for coupon in sorted(coupons, key=lambda coupon: (coupon.is_stackable, coupon.code)):
        order_base_subtotal = Money.total(_coupon_base_subtotal(problem, item, offers_by_id) for item in items)
        eligible_subtotal = Money.total(
            _coupon_base_subtotal(problem, item, offers_by_id) for item in items if coupon.covers(item.product_id)
        )
        if not coupon.minimum_met_by(eligible_subtotal, order_base_subtotal):
            raise ValueError(
                f"coupon {coupon.code.value} at {coupon.order_group.display_name} misses its minimum (BR-BP-9)"
            )
        discount = min(coupon.discount_on(eligible_subtotal), remaining)
        if discount.is_positive():
            applied_coupons.append(AppliedCoupon(coupon.code, discount))
            remaining -= discount
    return tuple(applied_coupons)


def _coupon_base_subtotal(problem: PlanProblem, item: PlannedItem, offers_by_id: dict[OfferId, Offer]) -> Money:
    return problem.coupon_base_price_for(offers_by_id[item.offer_id], item.payment_method) * item.quantity.units
