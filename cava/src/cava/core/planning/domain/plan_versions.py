from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal
from enum import StrEnum

from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId
from cava.core.planning.domain.offer import OfferId
from cava.core.planning.domain.plan_problem import PlanProblem
from cava.core.shared_kernel.money import Money

MATERIAL_AMOUNT = Money.of("50.00")
MATERIAL_PERCENT = Decimal(1)


class VersionReason(StrEnum):
    """Why a re-plan is a new version of a list still to buy, in the order they are reported (BR-BP-31)."""

    TOTAL_CHANGED = "total_changed"
    OFFER_INVALIDATED = "offer_invalidated"
    COUPON_INVALIDATED = "coupon_invalidated"
    DEADLINE_CHANGED = "deadline_changed"
    COMPLETENESS_CHANGED = "completeness_changed"


def version_reasons(current: BuyPlan, candidate: BuyPlan, problem: PlanProblem) -> tuple[VersionReason, ...]:
    """What makes `candidate` materially different from the `current` plan; empty means it is dropped.

    `problem` is the one the candidate was solved from: an offer or coupon it no longer holds is no longer valid.
    """
    reasons: list[VersionReason] = []
    if _total_changed(current.real_total, candidate.real_total):
        reasons.append(VersionReason.TOTAL_CHANGED)
    if _offer_invalidated(current, problem):
        reasons.append(VersionReason.OFFER_INVALIDATED)
    if _coupon_invalidated(current, problem):
        reasons.append(VersionReason.COUPON_INVALIDATED)
    if current.deadline_met != candidate.deadline_met:
        reasons.append(VersionReason.DEADLINE_CHANGED)
    if _unfulfillable_numbers(current) != _unfulfillable_numbers(candidate):
        reasons.append(VersionReason.COMPLETENESS_CHANGED)
    return tuple(reasons)


def _total_changed(current_total: Money, candidate_total: Money) -> bool:
    difference = abs(candidate_total.amount - current_total.amount)
    if difference >= MATERIAL_AMOUNT.amount:
        return True
    if current_total.is_zero():
        return False
    return difference * 100 >= abs(current_total.amount) * MATERIAL_PERCENT


def _offer_invalidated(current: BuyPlan, problem: PlanProblem) -> bool:
    units_by_offer: defaultdict[OfferId, int] = defaultdict(int)
    for order in current.source_orders:
        for item in order.bought_items:
            units_by_offer[item.offer_id] += item.quantity.units
    candidates = {offer.offer_id: offer for offer in problem.offers}
    for offer_id, units in units_by_offer.items():
        offer = candidates.get(offer_id)
        if offer is None:
            return True
        if offer.available_units is not None and offer.available_units < units:
            return True
    return False


def _coupon_invalidated(current: BuyPlan, problem: PlanProblem) -> bool:
    usable = {(coupon.order_group, coupon.code) for coupon in problem.verified_coupons()}
    for order in current.source_orders:
        codes = [applied.code for applied in order.coupons]
        if order.free_shipping_coupon is not None:
            codes.append(order.free_shipping_coupon)
        if any((order.order_group, code) not in usable for code in codes):
            return True
    return False


def _unfulfillable_numbers(plan: BuyPlan) -> frozenset[int]:
    return frozenset(line.line_number for line in plan.unfulfillable_lines)


class PlanHistory:
    """The plans of one shopping list: a plan's version is its 1-based position, oldest first, and the latest is the
    Current one; every other is Superseded (BR-BP-30)."""

    def __init__(self, plans: Iterable[BuyPlan]) -> None:
        self.plans = tuple(sorted(plans, key=lambda plan: (plan.created_at, str(plan.buy_plan_id.value))))

    def version_of(self, buy_plan_id: BuyPlanId) -> int:
        for position, plan in enumerate(self.plans, start=1):
            if plan.buy_plan_id == buy_plan_id:
                return position
        raise KeyError(buy_plan_id)

    def is_current(self, buy_plan_id: BuyPlanId) -> bool:
        return bool(self.plans) and self.plans[-1].buy_plan_id == buy_plan_id

    @property
    def current(self) -> BuyPlan | None:
        return self.plans[-1] if self.plans else None
