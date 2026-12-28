import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from typing import Literal

from cava.core.planning.domain.baselines import Saving, SingleStoreBaseline, cheapest_per_item_total
from cava.core.planning.domain.cashback import CashbackKind, CashbackRule, EarnedCashback, earned_cashback
from cava.core.planning.domain.coupon import Coupon, CouponCode
from cava.core.planning.domain.offer import Offer, OfferId, ShippingBasis
from cava.core.planning.domain.plan_problem import (
    Allocation,
    CouponUse,
    PlanProblem,
    PlanSolution,
    UnfulfillableLine,
    UnfulfillableReason,
)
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
    expected_arrival: date | None = None  # None: unknown, or saved before it was recorded
    arrival_is_estimated: bool = False

    def __post_init__(self) -> None:
        if self.arrival_is_estimated and self.expected_arrival is None:
            raise ValueError(f"offer {self.offer_id.value} cannot be marked as an estimated arrival without a date")

    @property
    def subtotal(self) -> Money:
        return self.unit_price * self.quantity.units


@dataclass(frozen=True, slots=True)
class ExtraItem:
    """Units bought beyond need because they lower the real total. It has no refs: nobody ordered them (BR-BP-19)."""

    line_number: int | None  # None: a useful extra, not an extra unit of a line
    label: str
    product_id: ProductId
    offer_id: OfferId
    payment_method: PaymentMethod
    quantity: Quantity
    unit_price: Money
    expected_arrival: date | None = None  # None: unknown, or saved before it was recorded
    arrival_is_estimated: bool = False

    def __post_init__(self) -> None:
        if self.arrival_is_estimated and self.expected_arrival is None:
            raise ValueError(f"offer {self.offer_id.value} cannot be marked as an estimated arrival without a date")

    @property
    def subtotal(self) -> Money:
        return self.unit_price * self.quantity.units


type BoughtItem = PlannedItem | ExtraItem


@dataclass(frozen=True, slots=True)
class LateItem:
    """A bought item that arrives after the plan's deadline (BR-BP-21)."""

    line_number: int | None  # None: a useful extra
    label: str
    offer_id: OfferId
    quantity: Quantity
    expected_arrival: date
    days_late: int  # calendar days
    refs: tuple[str, ...] = ()  # the line's; none for extras, which nobody ordered (BR-BP-27)
    arrival_is_estimated: bool = False


@dataclass(frozen=True, slots=True)
class AppliedCoupon:
    code: CouponCode
    discount: Money

    def __post_init__(self) -> None:
        if not self.discount.is_positive():
            raise ValueError(f"the applied coupon {self.code.value} needs a positive discount, got {self.discount}")


@dataclass(frozen=True, slots=True)
class CouponOutcome:
    """An order's charged shipping, coupons and the cashback they leave under one set of coupons; the optimistic total
    uses it (BR-BP-13, BR-BP-15)."""

    shipping: Money
    coupons: tuple[AppliedCoupon, ...] = ()
    free_shipping_coupon: CouponCode | None = None
    earned_cashback: tuple[EarnedCashback, ...] = ()

    @property
    def discount(self) -> Money:
        return Money.total(coupon.discount for coupon in self.coupons)

    @property
    def cashback(self) -> Money:
        return Money.total(earned.amount for earned in self.earned_cashback)


@dataclass(frozen=True, slots=True)
class SourceOrder:
    """One placed order per order group, paid with one payment method; shipping charged once and waived by the
    free-shipping threshold or a free-shipping coupon; coupons never take the order below zero; its totals count
    verified coupons only, and the optimistic outcome shows the order if its unverified coupons also work; its real
    total subtracts the cashback it earns later (BR-BP-6, BR-BP-7, BR-BP-10, BR-BP-12, BR-BP-13, BR-BP-15). Extras are
    listed apart from the needed items but count in every figure (BR-BP-19)."""

    order_group: OrderGroup
    items: tuple[PlannedItem, ...]
    shipping: Money
    coupons: tuple[AppliedCoupon, ...] = ()
    free_shipping_coupon: CouponCode | None = None  # set only when it waives a positive fee (BR-BP-12)
    optimistic_outcome: CouponOutcome | None = None  # None: unverified coupons change nothing on this order
    earned_cashback: tuple[EarnedCashback, ...] = ()
    extras: tuple[ExtraItem, ...] = ()
    shipping_basis: ShippingBasis | None = None  # None: saved before the basis was recorded

    def __post_init__(self) -> None:
        if not self.bought_items:
            raise ValueError(f"the order at {self.order_group.display_name} has no items")
        methods = {item.payment_method for item in self.bought_items}
        if len(methods) > 1:
            raise ValueError(
                f"the order at {self.order_group.display_name} mixes payment methods "
                f"{sorted(method.value for method in methods)} (BR-BP-7)"
            )
        _check_coupons(
            self.order_group, self.coupons, self.free_shipping_coupon, self.shipping, self.subtotal, "primary"
        )
        _check_cashback(self.order_group, self.earned_cashback, self.subtotal - self.discount, "primary")
        outcome = self.optimistic_outcome
        if outcome is None:
            return
        _check_coupons(
            self.order_group,
            outcome.coupons,
            outcome.free_shipping_coupon,
            outcome.shipping,
            self.subtotal,
            "optimistic",
        )
        _check_cashback(self.order_group, outcome.earned_cashback, self.subtotal - outcome.discount, "optimistic")
        if self.optimistic_real_total > self.real_total:
            raise ValueError(
                f"the optimistic real total of the order at {self.order_group.display_name} exceeds its real total "
                "(BR-BP-13)"
            )
        if outcome == self._primary_outcome:
            object.__setattr__(self, "optimistic_outcome", None)

    @property
    def bought_items(self) -> tuple[BoughtItem, ...]:
        return (*self.items, *self.extras)

    @property
    def payment_method(self) -> PaymentMethod:
        return self.bought_items[0].payment_method

    @property
    def subtotal(self) -> Money:
        return Money.total(item.subtotal for item in self.bought_items)

    @property
    def discount(self) -> Money:
        return Money.total(coupon.discount for coupon in self.coupons)

    @property
    def total(self) -> Money:
        return self.subtotal + self.shipping - self.discount

    @property
    def cashback(self) -> Money:
        return Money.total(earned.amount for earned in self.earned_cashback)

    @property
    def real_total(self) -> Money:
        return self.total - self.cashback

    @property
    def optimistic(self) -> CouponOutcome:
        if self.optimistic_outcome is not None:
            return self.optimistic_outcome
        return self._primary_outcome

    @property
    def optimistic_total(self) -> Money:
        return self.subtotal + self.optimistic.shipping - self.optimistic.discount

    @property
    def optimistic_real_total(self) -> Money:
        return self.optimistic_total - self.optimistic.cashback

    @property
    def _primary_outcome(self) -> CouponOutcome:
        return CouponOutcome(self.shipping, self.coupons, self.free_shipping_coupon, self.earned_cashback)


def _check_coupons(
    order_group: OrderGroup,
    coupons: tuple[AppliedCoupon, ...],
    free_shipping_coupon: CouponCode | None,
    shipping: Money,
    subtotal: Money,
    which: Literal["primary", "optimistic"],
) -> None:
    """The invariants shared by an order's primary figures and its optimistic outcome (BR-BP-10, BR-BP-12)."""
    optimistic = which == "optimistic"
    group_name = order_group.display_name
    seen_codes: set[CouponCode] = set()
    codes = [coupon.code for coupon in coupons] + ([] if free_shipping_coupon is None else [free_shipping_coupon])
    for code in codes:
        if code in seen_codes:
            raise ValueError(
                f"the optimistic coupons of the order at {group_name} apply coupon {code.value} twice"
                if optimistic
                else f"the order at {group_name} applies coupon {code.value} twice"
            )
        seen_codes.add(code)
    if free_shipping_coupon is not None and shipping.is_positive():
        subject = f"the optimistic outcome of the order at {group_name}" if optimistic else f"the order at {group_name}"
        raise ValueError(
            f"{subject} uses free-shipping coupon {free_shipping_coupon.value} "
            f"but charges shipping {shipping} (BR-BP-12)"
        )
    if Money.total(coupon.discount for coupon in coupons) > subtotal:
        raise ValueError(
            f"the optimistic coupons of the order at {group_name} exceed its subtotal (BR-BP-10)"
            if optimistic
            else f"the coupons of the order at {group_name} exceed its subtotal (BR-BP-10)"
        )


def _check_cashback(
    order_group: OrderGroup,
    earned: tuple[EarnedCashback, ...],
    subtotal_after_coupons: Money,
    which: Literal["primary", "optimistic"],
) -> None:
    """The cashback invariants shared by an order's primary figures and its optimistic outcome (BR-DSC-11,
    BR-DSC-12)."""
    group_name = order_group.display_name
    subject = (
        f"the optimistic outcome of the order at {group_name}"
        if which == "optimistic"
        else f"the order at {group_name}"
    )
    seen_providers: set[str] = set()
    for cashback in earned:
        if cashback.provider in seen_providers:
            raise ValueError(f"{subject} earns cashback from {cashback.provider} twice")
        seen_providers.add(cashback.provider)
        if cashback.amount > subtotal_after_coupons:
            raise ValueError(
                f"{subject} cashback from {cashback.provider} exceeds what its items cost after coupons (BR-DSC-11)"
            )
    portals = sorted(cashback.provider for cashback in earned if cashback.kind is CashbackKind.PORTAL)
    if len(portals) > 1:
        raise ValueError(f"{subject} earns cashback from portals {portals}; one order uses one portal (BR-DSC-12)")
    source_programs = sorted(cashback.provider for cashback in earned if cashback.kind is CashbackKind.SOURCE_PROGRAM)
    if len(source_programs) > 1:
        raise ValueError(
            f"{subject} earns cashback from own programs {source_programs}; a source has one own program (BR-DSC-12)"
        )


@dataclass(frozen=True, slots=True)
class BuyPlan:
    buy_plan_id: BuyPlanId
    shopping_list_id: ShoppingListId
    created_at: datetime
    source_orders: tuple[SourceOrder, ...]
    data_as_of: datetime | None = None  # oldest seen_at bought; None: nothing bought, or saved before it was recorded
    uses_stale_data: bool = False  # it buys an offer that was stale when planned (BR-BP-4)
    deadline: date | None = None  # the shopping list's when planned; None: no deadline
    unfulfillable_lines: tuple[UnfulfillableLine, ...] = ()  # by line number
    proven_optimal: bool | None = None  # False: the time limit came first; None: saved before it was recorded
    single_store: SingleStoreBaseline | None = None  # None: no store covers the lines, unproven, or not recorded
    cheapest_per_item_total: Money | None = None  # None: saved before it was recorded
    listings_awaiting_review: int | None = None  # when planned; None: saved before it was recorded
    refresh_failed_sources: tuple[str, ...] | None = None  # None: nothing to refresh, or not recorded; (): all fine
    version_reasons: tuple[str, ...] = ()  # why this re-plan became a new version (BR-BP-31); empty: not one

    def __post_init__(self) -> None:
        if not self.source_orders and not self.unfulfillable_lines:
            raise ValueError("a buy plan needs an order or an unfulfillable line")
        bought_lines = {item.line_number for item in self._bought_items}
        for unfulfillable in self.unfulfillable_lines:
            if unfulfillable.line_number in bought_lines:
                raise ValueError(f"line {unfulfillable.line_number} is both bought and unfulfillable (BR-BP-23)")
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError(f"the buy plan was created at a naive datetime {self.created_at.isoformat()}")
        if self.data_as_of is None:
            if self.uses_stale_data:
                raise ValueError("a buy plan that uses stale data needs its data as-of")
        elif self.data_as_of.tzinfo is None or self.data_as_of.utcoffset() is None:
            raise ValueError(f"the buy plan data is as of a naive datetime {self.data_as_of.isoformat()}")
        if self.deadline is not None:
            for item in self._bought_items:
                if item.expected_arrival is None:
                    raise ValueError(
                        f"a buy plan with a deadline buys offer {item.offer_id.value}, which has no expected arrival"
                    )
        if self.listings_awaiting_review is not None and self.listings_awaiting_review < 0:
            raise ValueError(f"a buy plan cannot have {self.listings_awaiting_review} listings awaiting review")

    @property
    def late_items(self) -> tuple[LateItem, ...]:
        """One entry per bought item, the latest first, then by line and offer; useful extras come last."""
        if self.deadline is None:
            return ()
        late_items = [
            LateItem(
                line_number=item.line_number,
                label=item.line_label if isinstance(item, PlannedItem) else item.label,
                offer_id=item.offer_id,
                quantity=item.quantity,
                expected_arrival=item.expected_arrival,
                days_late=(item.expected_arrival - self.deadline).days,
                refs=item.refs if isinstance(item, PlannedItem) else (),
                arrival_is_estimated=item.arrival_is_estimated,
            )
            for item in self._bought_items
            if item.expected_arrival is not None and item.expected_arrival > self.deadline
        ]
        return tuple(
            sorted(
                late_items,
                key=lambda late: (-late.days_late, late.line_number is None, late.line_number or 0, late.offer_id),
            )
        )

    @property
    def deadline_met(self) -> bool | None:
        """None without a deadline, and when nothing is bought: nothing arrives then."""
        return None if self.deadline is None or not self.source_orders else not self.late_items

    @property
    def is_complete(self) -> bool:
        return not self.unfulfillable_lines

    @property
    def single_store_saving(self) -> Saving | None:
        return None if self.single_store is None else Saving.against(self.single_store.total, self.real_total)

    @property
    def cheapest_per_item_saving(self) -> Saving | None:
        total = self.cheapest_per_item_total
        return None if total is None else Saving.against(total, self.real_total)

    @property
    def _bought_items(self) -> tuple[BoughtItem, ...]:
        return tuple(item for order in self.source_orders for item in order.bought_items)

    @property
    def pay_now(self) -> Money:
        """What leaves the account at checkout: items plus shipping minus coupon discounts (BR-BP-15)."""
        return Money.total(order.total for order in self.source_orders)

    @property
    def optimistic_pay_now(self) -> Money:
        """What would leave the account if the unverified coupons also work (BR-BP-13); for information, never the
        plan's cost."""
        return Money.total(order.optimistic_total for order in self.source_orders)

    @property
    def cashback(self) -> Money:
        return Money.total(order.cashback for order in self.source_orders)

    @property
    def real_total(self) -> Money:
        """What the plan really costs once the cashback comes back; the optimizer minimizes it (BR-BP-15)."""
        return self.pay_now - self.cashback

    @property
    def optimistic_cashback(self) -> Money:
        return Money.total(order.optimistic.cashback for order in self.source_orders)

    @property
    def optimistic_real_total(self) -> Money:
        return self.optimistic_pay_now - self.optimistic_cashback

    @classmethod
    def from_solution(
        cls,
        buy_plan_id: BuyPlanId,
        shopping_list: ShoppingList,
        problem: PlanProblem,
        solution: PlanSolution,
        created_at: datetime,
        *,
        listings_awaiting_review: int | None = None,
    ) -> BuyPlan:
        """Builds the plan in exact Decimal from a solver solution, re-checking it against the problem."""
        source_orders = _source_orders_of(
            shopping_list,
            problem,
            solution.allocations,
            solution.coupon_uses,
            solution.optimistic_coupon_uses,
            solution.uncovered_lines,
        )
        bought_offers = [problem.offer(allocation.offer_id) for allocation in solution.allocations]
        most_days_late = max((problem.days_late(offer) for offer in bought_offers), default=0)
        return cls(
            buy_plan_id=buy_plan_id,
            shopping_list_id=shopping_list.shopping_list_id,
            created_at=created_at,
            source_orders=source_orders,
            data_as_of=min(
                (offer.seen_at for offer in bought_offers),
                key=lambda seen_at: seen_at.astimezone(UTC),
                default=None,
            ),
            uses_stale_data=any(offer.offer_id in problem.stale_offer_ids for offer in bought_offers),
            deadline=problem.deadline,
            unfulfillable_lines=_unfulfillable_lines_of(problem, solution.uncovered_lines),
            proven_optimal=solution.proven_optimal,
            single_store=_single_store_of(shopping_list, problem, solution),
            cheapest_per_item_total=cheapest_per_item_total(problem, solution.uncovered_lines, most_days_late),
            listings_awaiting_review=listings_awaiting_review,
        )


def _unfulfillable_lines_of(problem: PlanProblem, uncovered_lines: Set[int]) -> tuple[UnfulfillableLine, ...]:
    uncovered = [
        UnfulfillableLine.of(line, UnfulfillableReason.NO_VALID_COMBINATION)
        for line in problem.lines
        if line.line_number in uncovered_lines
    ]
    return tuple(sorted((*problem.unfulfillable_lines, *uncovered), key=lambda line: line.line_number))


def _single_store_of(
    shopping_list: ShoppingList, problem: PlanProblem, solution: PlanSolution
) -> SingleStoreBaseline | None:
    single_store = solution.single_store
    if single_store is None:
        return None
    orders = _source_orders_of(
        shopping_list, problem, single_store.allocations, single_store.coupon_uses, None, solution.uncovered_lines
    )
    if len(orders) != 1:
        raise ValueError(f"the single-store solution has {len(orders)} orders (BR-BP-26)")
    return SingleStoreBaseline(orders[0].order_group, orders[0].real_total)


def _source_orders_of(
    shopping_list: ShoppingList,
    problem: PlanProblem,
    allocations: Sequence[Allocation],
    coupon_uses: tuple[CouponUse, ...],
    optimistic_coupon_uses: tuple[CouponUse, ...] | None,
    uncovered_lines: Set[int],
) -> tuple[SourceOrder, ...]:
    """The exact orders of the solver's units and coupons, re-checked against the problem."""
    offers_by_id = {offer.offer_id: offer for offer in problem.offers}
    _check_allocations(shopping_list, problem, allocations, uncovered_lines, offers_by_id)
    items, extras = _needed_items_and_extras(shopping_list, problem, allocations, offers_by_id)
    items_by_group: defaultdict[OrderGroup, list[PlannedItem]] = defaultdict(list)
    for item in items:
        items_by_group[offers_by_id[item.offer_id].order_group].append(item)
    extras_by_group: defaultdict[OrderGroup, list[ExtraItem]] = defaultdict(list)
    for extra in extras:
        extras_by_group[offers_by_id[extra.offer_id].order_group].append(extra)
    placed_groups = items_by_group.keys() | extras_by_group.keys()
    coupons_by_group = _checked_coupons_by_group(problem, coupon_uses, placed_groups)
    for group, group_coupons in coupons_by_group.items():
        for coupon in group_coupons:
            if not coupon.is_verified:
                raise ValueError(
                    f"the solution counts unverified coupon {coupon.code.value} at {group.display_name} "
                    "in the primary total (BR-BP-13)"
                )
    optimistic_coupons_by_group = (
        coupons_by_group
        if optimistic_coupon_uses is None
        else _checked_coupons_by_group(problem, optimistic_coupon_uses, placed_groups)
    )

    source_orders: list[SourceOrder] = []
    for group in sorted(placed_groups, key=lambda group: group.sort_key):
        order_items = tuple(
            sorted(
                items_by_group[group],
                key=lambda item: (item.line_number, item.offer_id, item.payment_method.value),
            )
        )
        order_extras = tuple(
            sorted(
                extras_by_group[group],
                key=lambda extra: (
                    extra.line_number is None,
                    extra.line_number or 0,
                    extra.offer_id,
                    extra.payment_method.value,
                ),
            )
        )
        bought_items: tuple[BoughtItem, ...] = (*order_items, *order_extras)
        subtotal = Money.total(item.subtotal for item in bought_items)
        units = sum(item.quantity.units for item in bought_items)
        shipping_before_coupons = problem.shipping_for(group, subtotal, units)
        shipping_basis = problem.shipping_rule_for(group).basis
        cashback_rules = problem.cashback_rules_for(group)
        primary_coupons = coupons_by_group.get(group, [])
        optimistic_coupons = optimistic_coupons_by_group.get(group, [])
        primary = _with_cashback(
            _coupon_outcome(problem, primary_coupons, bought_items, offers_by_id, shipping_before_coupons),
            primary_coupons,
            subtotal,
            cashback_rules,
        )
        optimistic = _with_cashback(
            _coupon_outcome(problem, optimistic_coupons, bought_items, offers_by_id, shipping_before_coupons),
            optimistic_coupons,
            subtotal,
            cashback_rules,
        )
        # Only a time-limited optimistic solve can do worse; the optimistic real total is never above the primary
        # one.
        optimistic_is_worse = _real_total_of(subtotal, optimistic) > _real_total_of(subtotal, primary)
        source_orders.append(
            SourceOrder(
                group,
                order_items,
                primary.shipping,
                primary.coupons,
                primary.free_shipping_coupon,
                None if optimistic_is_worse else optimistic,
                primary.earned_cashback,
                order_extras,
                shipping_basis,
            )
        )
    return tuple(source_orders)


def _check_allocations(
    shopping_list: ShoppingList,
    problem: PlanProblem,
    allocations: Sequence[Allocation],
    uncovered_lines: Set[int],
    offers_by_id: Mapping[OfferId, Offer],
) -> None:
    """Re-checks the solver's units: demand and extras bounds (BR-BP-1, BR-BP-19), nothing for unfulfillable lines
    (BR-BP-23), offer limits (BR-BP-3) and one payment method per order (BR-BP-7)."""
    line_numbers = {line.line_number for line in shopping_list.lines}
    unknown_uncovered_lines = sorted(uncovered_lines - {line.line_number for line in problem.lines})
    if unknown_uncovered_lines:
        raise ValueError(f"the solution leaves out unknown lines {unknown_uncovered_lines}")
    unfulfillable_lines = uncovered_lines | {line.line_number for line in problem.unfulfillable_lines}
    units_by_line: defaultdict[int | None, int] = defaultdict(int)
    units_by_offer: defaultdict[OfferId, int] = defaultdict(int)
    extra_units_by_offer: defaultdict[OfferId, int] = defaultdict(int)
    methods_by_group: defaultdict[OrderGroup, set[str]] = defaultdict(set)
    for allocation in allocations:
        if allocation.line_number is not None and allocation.line_number not in line_numbers:
            raise ValueError(f"the solution references an unknown line {allocation.line_number}")
        offer = offers_by_id.get(allocation.offer_id)
        if offer is None:
            raise ValueError(f"the solution references an unknown offer {allocation.offer_id.value}")
        if offer.unit_price_for(allocation.payment_method) is None:
            raise ValueError(f"offer {offer.offer_id.value} has no {allocation.payment_method} price")
        units_by_line[allocation.line_number] += allocation.units.units
        units_by_offer[offer.offer_id] += allocation.units.units
        if allocation.line_number is None:
            extra_units_by_offer[offer.offer_id] += allocation.units.units
        methods_by_group[offer.order_group].add(allocation.payment_method.value)

    for line in shopping_list.lines:
        units = units_by_line[line.line_number]
        if line.line_number in unfulfillable_lines:
            if units > 0:
                raise ValueError(
                    f"the solution buys {units} units for unfulfillable line {line.line_number} (BR-BP-23)"
                )
            continue
        if units < line.quantity.units:
            raise ValueError(
                f"line {line.line_number} needs {line.quantity.units} units, the solution covers {units} (BR-BP-1)"
            )
        if units > line.quantity.units + line.extra_units_cap:
            raise ValueError(
                f"line {line.line_number} needs {line.quantity.units} units and allows {line.extra_units_cap} extra, "
                f"the solution buys {units} (BR-BP-19)"
            )
    known_extra_offers: set[OfferId] = set()
    for useful_extra in shopping_list.useful_extras:
        offer_ids = {offer.offer_id for offer in problem.candidate_offers_for_extra(useful_extra)}
        known_extra_offers |= offer_ids
        units = sum(extra_units_by_offer[offer_id] for offer_id in offer_ids)
        if units > 1:
            raise ValueError(f"the solution buys {units} units of useful extra {useful_extra.label} (BR-BP-19)")
    for offer_id in extra_units_by_offer:
        if offer_id not in known_extra_offers:
            raise ValueError(f"the solution buys offer {offer_id.value} as an unknown useful extra (BR-BP-19)")
    for offer_id, units in units_by_offer.items():
        available_units = offers_by_id[offer_id].available_units
        if available_units is not None and units > available_units:
            raise ValueError(
                f"offer {offer_id.value} allows {available_units} units, the solution takes {units} (BR-BP-3)"
            )
    for group, methods in methods_by_group.items():
        if len(methods) > 1:
            raise ValueError(f"the solution pays the order at {group.display_name} with {sorted(methods)} (BR-BP-7)")


def _needed_items_and_extras(
    shopping_list: ShoppingList,
    problem: PlanProblem,
    allocations: Sequence[Allocation],
    offers_by_id: Mapping[OfferId, Offer],
) -> tuple[list[PlannedItem], list[ExtraItem]]:
    """Each line's cheapest units are the needed ones, which carry its refs; the rest are extras. The split never
    changes a total (BR-BP-19)."""
    label_by_extra_offer = {
        offer.offer_id: useful_extra.label
        for useful_extra in shopping_list.useful_extras
        for offer in problem.candidate_offers_for_extra(useful_extra)
    }
    lines_by_number = {line.line_number: line for line in shopping_list.lines}
    needed_units_left = {line.line_number: line.quantity.units for line in shopping_list.lines}
    items: list[PlannedItem] = []
    extras: list[ExtraItem] = []
    priced_allocations = [
        (offers_by_id[allocation.offer_id].unit_prices[allocation.payment_method], allocation)
        for allocation in allocations
    ]
    for unit_price, allocation in sorted(
        priced_allocations, key=lambda priced: (priced[0], priced[1].offer_id, priced[1].payment_method.value)
    ):
        offer = offers_by_id[allocation.offer_id]
        if allocation.line_number is None:
            needed_units = 0
            label = label_by_extra_offer[offer.offer_id]
        else:
            line = lines_by_number[allocation.line_number]
            label = line.label
            needed_units = min(allocation.units.units, needed_units_left[line.line_number])
            needed_units_left[line.line_number] -= needed_units
            if needed_units > 0:
                items.append(
                    PlannedItem(
                        line_number=line.line_number,
                        line_label=line.label,
                        product_id=offer.product_id,
                        offer_id=offer.offer_id,
                        payment_method=allocation.payment_method,
                        quantity=Quantity(needed_units),
                        unit_price=unit_price,
                        refs=line.refs,
                        expected_arrival=offer.expected_arrival,
                        arrival_is_estimated=offer.arrival_is_estimated,
                    )
                )
        extra_units = allocation.units.units - needed_units
        if extra_units > 0:
            extras.append(
                ExtraItem(
                    line_number=allocation.line_number,
                    label=label,
                    product_id=offer.product_id,
                    offer_id=offer.offer_id,
                    payment_method=allocation.payment_method,
                    quantity=Quantity(extra_units),
                    unit_price=unit_price,
                    expected_arrival=offer.expected_arrival,
                    arrival_is_estimated=offer.arrival_is_estimated,
                )
            )
    return items, extras


def _checked_coupons_by_group(
    problem: PlanProblem,
    coupon_uses: tuple[CouponUse, ...],
    placed_groups: Set[OrderGroup],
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
        if group not in placed_groups:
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


def _coupon_outcome(
    problem: PlanProblem,
    coupons: list[Coupon],
    items: Sequence[BoughtItem],
    offers_by_id: dict[OfferId, Offer],
    shipping_before_coupons: Money,
) -> CouponOutcome:
    """The charged shipping and exact discounts of one order under one coupon choice; a free-shipping coupon is kept
    only when it waives a positive fee (BR-BP-12)."""
    applied = _applied_coupons(
        problem, [coupon for coupon in coupons if not coupon.is_free_shipping], items, offers_by_id
    )
    free_shipping = [coupon for coupon in coupons if coupon.is_free_shipping]
    if not free_shipping:
        return CouponOutcome(shipping_before_coupons, applied)
    if len(free_shipping) > 1:
        codes = sorted(coupon.code.value for coupon in free_shipping)
        raise ValueError(
            f"the solution uses free-shipping coupons {codes} at {free_shipping[0].order_group.display_name}; "
            "one order uses one (BR-BP-12)"
        )
    coupon = free_shipping[0]
    order_base_subtotal = Money.total(_coupon_base_subtotal(problem, item, offers_by_id) for item in items)
    eligible_subtotal = Money.total(
        _coupon_base_subtotal(problem, item, offers_by_id) for item in items if coupon.covers(item.product_id)
    )
    if not coupon.waives_shipping_for(eligible_subtotal, order_base_subtotal):
        raise ValueError(
            f"free-shipping coupon {coupon.code.value} at {coupon.order_group.display_name} misses its minimum "
            "or has no eligible item (BR-BP-12)"
        )
    if shipping_before_coupons.is_positive():
        return CouponOutcome(Money.zero(), applied, coupon.code)
    return CouponOutcome(shipping_before_coupons, applied)


def _with_cashback(
    outcome: CouponOutcome, coupons: list[Coupon], items_subtotal: Money, rules: tuple[CashbackRule, ...]
) -> CouponOutcome:
    """The cashback an order earns under one coupon choice; only the coupons it really uses (discounting, or waiving
    a positive fee) can void a rule (BR-DSC-12)."""
    used_codes = {coupon.code for coupon in outcome.coupons}
    if outcome.free_shipping_coupon is not None:
        used_codes.add(outcome.free_shipping_coupon)
    used_coupons = [coupon for coupon in coupons if coupon.code in used_codes]
    return replace(outcome, earned_cashback=earned_cashback(rules, items_subtotal, outcome.discount, used_coupons))


def _real_total_of(subtotal: Money, outcome: CouponOutcome) -> Money:
    return subtotal + outcome.shipping - outcome.discount - outcome.cashback


def _applied_coupons(
    problem: PlanProblem,
    coupons: list[Coupon],
    items: Sequence[BoughtItem],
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


def _coupon_base_subtotal(problem: PlanProblem, item: BoughtItem, offers_by_id: dict[OfferId, Offer]) -> Money:
    return problem.coupon_base_price_for(offers_by_id[item.offer_id], item.payment_method) * item.quantity.units
