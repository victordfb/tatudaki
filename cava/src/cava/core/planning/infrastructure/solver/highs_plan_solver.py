import time
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import timedelta

import highspy

from cava.core.planning.application.ports.plan_solver import NoFeasiblePlan, SolverFailure, SolverGaveUp
from cava.core.planning.domain.cashback import CashbackKind, CashbackRule
from cava.core.planning.domain.coupon import (
    AmountOff,
    Coupon,
    CouponCode,
    CouponMinimumBase,
    FreeShipping,
    PercentOff,
)
from cava.core.planning.domain.offer import Offer, OfferId
from cava.core.planning.domain.plan_problem import Allocation, CouponUse, PlanProblem, PlanSolution
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, Quantity
from cava.core.shared_kernel.result import Err, Ok, Result

type AllocationKey = tuple[int | None, OfferId, PaymentMethod]  # no line number: a useful extra
type CouponKey = tuple[OrderGroup, CouponCode]

# Prices are integral centavos, so an absolute gap below one centavo makes the optimum exact to the centavo.
_MIP_ABSOLUTE_GAP = 0.005
_FEASIBLE_SOLUTION_STATUS = 2
# Slack on the first optimum when looking for fewer units: absorbs float noise, stays far below one centavo.
_SAME_REAL_TOTAL_TOLERANCE = 0.001
# Share of the budget the primary solves leave for the optimistic solve and for HiGHS stopping slightly late.
_RESERVED_BUDGET_SHARE = 0.1


@dataclass(frozen=True, slots=True)
class _SolveBudget:
    """The time all solver passes share, counted from the start of PlanSolver.solve."""

    total_seconds: float
    started_at: float
    monotonic_seconds: Callable[[], float]

    def left_for_primary_solves(self) -> float:
        return self.left_for_optimistic_solve() - self.total_seconds * _RESERVED_BUDGET_SHARE

    def left_for_optimistic_solve(self) -> float:
        return self.started_at + self.total_seconds - self.monotonic_seconds()


class HighsPlanSolver:
    """Exact MILP over the valid (line, offer, payment method) pairs of §8, paying each placed order with one method,
    choosing the coupons of each placed order and waiving shipping on orders that reach their free-shipping threshold
    or use a free-shipping coupon, and earning the best cashback; both solves minimize the real total (BR-BP-15). The
    plan uses verified coupons only; when unverified coupons exist, another solve
    with the plan's allocations fixed chooses the coupons of the optimistic total (BR-BP-13).

    It may buy units beyond need when they lower the real total. A plan holding such extras is solved again for the
    fewest units at the same real total, which drops extras that save nothing (BR-BP-19).

    All solves share one time limit, model building included. The primary solves stop at 90% of it, so the optimistic
    one still gets a turn. When time runs out the best valid plan found stands; it may hold an extra that saves nothing.

    Prices become floats only here; the domain recomputes every total and every coupon discount in Decimal from the
    allocations and the coupon uses.
    """

    def __init__(self, monotonic_seconds: Callable[[], float] = time.monotonic) -> None:
        self._monotonic_seconds = monotonic_seconds

    def solve(self, problem: PlanProblem, time_limit: timedelta) -> Result[PlanSolution, SolverFailure]:
        budget = _SolveBudget(time_limit.total_seconds(), self._monotonic_seconds(), self._monotonic_seconds)
        verified_coupons = problem.verified_coupons()
        match _solve_model(problem, verified_coupons, budget.left_for_primary_solves, fixed_units=None):
            case Err() as failure:
                return failure
            case Ok(primary_solution):
                pass
        if len(verified_coupons) == len(problem.coupons):
            return Ok(primary_solution)
        fixed_units = {
            (each.line_number, each.offer_id, each.payment_method): each.units.units
            for each in primary_solution.allocations
        }
        # The fixed-allocation solve is always feasible; if it fails or no time is left, the optimistic total equals
        # the primary one.
        match _solve_model(problem, problem.coupons, budget.left_for_optimistic_solve, fixed_units=fixed_units):
            case Ok(optimistic_solution):
                return Ok(replace(primary_solution, optimistic_coupon_uses=optimistic_solution.coupon_uses))
            case Err():
                return Ok(primary_solution)


def _solve_model(
    problem: PlanProblem,
    coupons: tuple[Coupon, ...],
    seconds_left: Callable[[], float],
    fixed_units: Mapping[AllocationKey, int] | None,
) -> Result[PlanSolution, SolverFailure]:
    """Builds and solves the MILP with the given coupons; fixed_units, when given, pins every allocation."""
    highs = highspy.Highs()  # type: ignore[no-untyped-call]  # highspy leaves Highs.__init__ unannotated
    highs.silent()
    highs.setOptionValue("mip_rel_gap", 0.0)
    highs.setOptionValue("mip_abs_gap", _MIP_ABSOLUTE_GAP)
    highs.setOptionValue("random_seed", 0)

    capacities = {offer.offer_id: _capacity_of(offer, problem) for offer in problem.offers}
    units_bought: dict[AllocationKey, highspy.highs_var] = {}
    offers_by_useful_extra = [problem.candidate_offers_for_extra(extra) for extra in problem.useful_extras]
    candidates: list[tuple[int | None, tuple[Offer, ...]]] = [
        *((line.line_number, problem.candidate_offers_for(line)) for line in problem.lines),
        *((None, offers) for offers in offers_by_useful_extra),
    ]
    for line_number, offers in candidates:
        for offer in offers:
            for method, price in sorted(offer.unit_prices.items(), key=lambda priced: priced[0].value):
                key = (line_number, offer.offer_id, method)
                lower, upper = (
                    (0, capacities[offer.offer_id])
                    if fixed_units is None
                    else (fixed_units.get(key, 0), fixed_units.get(key, 0))
                )
                units_bought[key] = highs.addIntegral(lb=lower, ub=upper, obj=float(price.amount))
    order_placed: dict[OrderGroup, highspy.highs_var] = {
        group: highs.addBinary(obj=float(problem.shipping_fee_for(group).amount)) for group in problem.order_groups()
    }
    methods_by_group: dict[OrderGroup, list[PaymentMethod]] = {
        group: sorted(
            {method for offer in problem.offers if offer.order_group == group for method in offer.unit_prices},
            key=lambda method: method.value,
        )
        for group in problem.order_groups()
    }
    payment_method_chosen: dict[tuple[OrderGroup, PaymentMethod], highspy.highs_var] = {
        (group, method): highs.addBinary(obj=0.0) for group, methods in methods_by_group.items() for method in methods
    }

    # c1 (BR-BP-1, BR-BP-19): every line receives at least its quantity and at most its cap of extra units.
    for line in problem.lines:
        line_units = highs.qsum([variable for key, variable in units_bought.items() if key[0] == line.line_number])
        highs.addConstr(line_units >= line.quantity.units)
        highs.addConstr(line_units <= line.quantity.units + line.extra_units_cap)
    # c1b (BR-BP-19): at most one unit of each useful extra.
    for extra_offers in offers_by_useful_extra:
        extra_units = [
            units_bought[(None, offer.offer_id, method)] for offer in extra_offers for method in offer.unit_prices
        ]
        if extra_units:
            highs.addConstr(highs.qsum(extra_units) <= 1)
    # c2 + c3 (BR-BP-3, BR-BP-6): an offer sells at most its capacity, and only when its group's order is placed,
    # which charges that group's shipping once.
    for offer in problem.offers:
        offer_units = [variable for key, variable in units_bought.items() if key[1] == offer.offer_id]
        highs.addConstr(highs.qsum(offer_units) <= capacities[offer.offer_id] * order_placed[offer.order_group])
    # c4 (BR-BP-7): a placed order is paid with exactly one method, and an offer sells with a method only when its
    # order uses it.
    for group, methods in methods_by_group.items():
        group_methods = [payment_method_chosen[(group, method)] for method in methods]
        highs.addConstr(highs.qsum(group_methods) == order_placed[group])
    for offer in problem.offers:
        for method in offer.unit_prices:
            method_units = [
                variable
                for (_, offer_id, bought_method), variable in units_bought.items()
                if offer_id == offer.offer_id and bought_method == method
            ]
            if method_units:
                highs.addConstr(
                    highs.qsum(method_units)
                    <= capacities[offer.offer_id] * payment_method_chosen[(offer.order_group, method)]
                )

    coupon_used, coupon_discount = _add_coupon_constraints(
        highs, problem, coupons, units_bought, order_placed, capacities
    )
    _add_free_shipping_constraints(highs, problem, coupons, units_bought, order_placed, coupon_used)
    _add_cashback_constraints(
        highs, problem, coupons, units_bought, order_placed, coupon_used, coupon_discount, capacities
    )

    if not _minimize_within(highs, seconds_left):
        return Err(SolverGaveUp("no time left to start the solve"))
    solution = _solution_of(highs, units_bought, coupon_used)
    if fixed_units is not None:
        return solution
    needed_units = sum(line.quantity.units for line in problem.lines)
    return solution.map(
        lambda cheapest: _with_fewest_units(highs, cheapest, needed_units, units_bought, coupon_used, seconds_left)
    )


def _minimize_within(
    highs: highspy.Highs,
    seconds_left: Callable[[], float],
    objective: highspy.highs_linear_expression | None = None,
) -> bool:
    """Minimizes the given objective, or the model's own, in the time left; False when there is none and nothing ran."""
    seconds = seconds_left()
    if seconds <= 0:
        return False
    # HiGHS counts time_limit from zero on every MIP run, also when the same Highs object is solved again.
    highs.setOptionValue("time_limit", seconds)
    highs.minimize(objective)
    return True


def _with_fewest_units(
    highs: highspy.Highs,
    cheapest: PlanSolution,
    needed_units: int,
    units_bought: dict[AllocationKey, highspy.highs_var],
    coupon_used: dict[CouponKey, highspy.highs_var],
    seconds_left: Callable[[], float],
) -> PlanSolution:
    """Re-solves the just-solved model for the fewest units at the same real total (BR-BP-19). Needed units are fixed,
    so only extras can go. The cheapest solution stands when it is not proven optimal, when no time is left, and when
    this solve fails or times out without finding fewer units."""
    if not cheapest.proven_optimal or _units_in(cheapest) <= needed_units:
        return cheapest
    real_total, _ = highs.getObjective()
    highs.addConstr(real_total <= highs.getObjectiveValue() + _SAME_REAL_TOTAL_TOLERANCE)
    if not _minimize_within(highs, seconds_left, highs.qsum(units_bought.values())):
        return cheapest
    match _solution_of(highs, units_bought, coupon_used):
        case Ok(fewer) if fewer.proven_optimal or _units_in(fewer) < _units_in(cheapest):
            # proven_optimal describes the real total, which the first solve proved.
            return replace(fewer, proven_optimal=True)
        case _:
            return cheapest


def _units_in(solution: PlanSolution) -> int:
    return sum(allocation.units.units for allocation in solution.allocations)


def _add_coupon_constraints(
    highs: highspy.Highs,
    problem: PlanProblem,
    coupons: tuple[Coupon, ...],
    units_bought: dict[AllocationKey, highspy.highs_var],
    order_placed: dict[OrderGroup, highspy.highs_var],
    capacities: dict[OfferId, int],
) -> tuple[dict[CouponKey, highspy.highs_var], dict[CouponKey, highspy.highs_var]]:
    """Adds z[k] (coupon k is used) for every given coupon and d[k] (its discount, rewarded in the objective) for every
    discount coupon; a free-shipping coupon is rewarded through the shipping it waives.

    d[k] is continuous: it only steers the choice, and the domain recomputes the exact half-up discount.
    """
    offers_by_id = {offer.offer_id: offer for offer in problem.offers}
    coupon_used: dict[CouponKey, highspy.highs_var] = {}
    coupon_discount: dict[CouponKey, highspy.highs_var] = {}
    discount_bounds: dict[CouponKey, float] = {}
    for coupon in coupons:
        key = (coupon.order_group, coupon.code)
        coupon_used[key] = highs.addBinary(obj=0.0)
        if not coupon.is_free_shipping:
            discount_bounds[key] = _discount_bound_of(coupon, problem, capacities)
            coupon_discount[key] = highs.addVariable(lb=0.0, ub=discount_bounds[key], obj=-1.0)

    for coupon in coupons:
        key = (coupon.order_group, coupon.code)
        used = coupon_used[key]
        eligible_units = [
            variable
            for (_, offer_id, _), variable in units_bought.items()
            if (offer := offers_by_id[offer_id]).order_group == coupon.order_group and coupon.covers(offer.product_id)
        ]
        eligible_base = [
            float(problem.coupon_base_price_for(offer, method).amount) * variable
            for (_, offer_id, method), variable in units_bought.items()
            if (offer := offers_by_id[offer_id]).order_group == coupon.order_group and coupon.covers(offer.product_id)
        ]
        order_base = [
            float(problem.coupon_base_price_for(offer, method).amount) * variable
            for (_, offer_id, method), variable in units_bought.items()
            if (offer := offers_by_id[offer_id]).order_group == coupon.order_group
        ]
        # c6 (BR-BP-9): a coupon is used only on its own placed order and only when its minimum is met.
        highs.addConstr(used <= order_placed[coupon.order_group])
        if coupon.minimum is not None:
            minimum_base = eligible_base if coupon.minimum.base is CouponMinimumBase.ELIGIBLE_ITEMS else order_base
            highs.addConstr(highs.qsum(minimum_base) >= float(coupon.minimum.amount.amount) * used)
        # c6b (BR-BP-9, BR-BP-12): a coupon is used only on an order holding an eligible item.
        highs.addConstr(used <= highs.qsum(eligible_units))
        if coupon.is_free_shipping:
            continue
        discount = coupon_discount[key]
        # c7 (BR-BP-10): a percent coupon gives at most its rate of the eligible subtotal and its cap; a fixed one at
        # most its face value and the eligible subtotal.
        match coupon.discount:
            case PercentOff(percent=percent):
                highs.addConstr(discount <= float(percent / 100) * highs.qsum(eligible_base))
                highs.addConstr(discount <= discount_bounds[key] * used)
            case AmountOff(amount=amount):
                highs.addConstr(discount <= float(amount.amount) * used)
                highs.addConstr(discount <= highs.qsum(eligible_base))

    coupons_by_group: defaultdict[OrderGroup, list[Coupon]] = defaultdict(list)
    for coupon in coupons:
        coupons_by_group[coupon.order_group].append(coupon)
    for group, group_coupons in coupons_by_group.items():
        paid = [
            float(offers_by_id[offer_id].unit_prices[method].amount) * variable
            for (_, offer_id, method), variable in units_bought.items()
            if offers_by_id[offer_id].order_group == group
        ]
        group_discounts = [
            coupon_discount[(group, coupon.code)] for coupon in group_coupons if not coupon.is_free_shipping
        ]
        # No order goes negative (BR-BP-10): coupons never discount more than the items paid.
        if group_discounts:
            highs.addConstr(highs.qsum(group_discounts) <= highs.qsum(paid))
        # c8 (BR-BP-11): at most one non-stackable coupon per order.
        non_stackable = [coupon_used[(group, coupon.code)] for coupon in group_coupons if not coupon.is_stackable]
        if len(non_stackable) >= 2:
            highs.addConstr(highs.qsum(non_stackable) <= 1)
        # c8b (BR-BP-12): one free-shipping coupon per order.
        free_shipping = [coupon_used[(group, coupon.code)] for coupon in group_coupons if coupon.is_free_shipping]
        if len(free_shipping) >= 2:
            highs.addConstr(highs.qsum(free_shipping) <= 1)

    coupons_by_usage_key: defaultdict[tuple[str, CouponCode], list[Coupon]] = defaultdict(list)
    for coupon in coupons:
        coupons_by_usage_key[coupon.usage_key].append(coupon)
    for same_code_coupons in coupons_by_usage_key.values():
        # BR-DSC-9: a single-use code is used on at most one order of the plan.
        if len(same_code_coupons) >= 2 and not same_code_coupons[0].multi_use:
            highs.addConstr(
                highs.qsum([coupon_used[(coupon.order_group, coupon.code)] for coupon in same_code_coupons]) <= 1
            )
    return coupon_used, coupon_discount


def _add_free_shipping_constraints(
    highs: highspy.Highs,
    problem: PlanProblem,
    coupons: tuple[Coupon, ...],
    units_bought: dict[AllocationKey, highspy.highs_var],
    order_placed: dict[OrderGroup, highspy.highs_var],
    coupon_used: dict[CouponKey, highspy.highs_var],
) -> None:
    """Adds shipping_waived[g] for every group with a fee to waive by its threshold or a free-shipping coupon (§8
    constraint 5)."""
    offers_by_id = {offer.offer_id: offer for offer in problem.offers}
    for group in problem.order_groups():
        rule = problem.shipping_rule_for(group)
        if not rule.fee.is_positive():
            continue
        free_shipping_used = [
            coupon_used[(group, coupon.code)]
            for coupon in coupons
            if coupon.order_group == group and coupon.is_free_shipping
        ]
        if rule.free_shipping_threshold is None and not free_shipping_used:
            continue
        shipping_waived = highs.addBinary(obj=-float(rule.fee.amount))
        highs.addConstr(shipping_waived <= order_placed[group])
        waivers = list(free_shipping_used)
        if rule.free_shipping_threshold is not None:
            threshold_reached = highs.addBinary(obj=0.0)
            paid = [
                float(offers_by_id[offer_id].unit_prices[method].amount) * variable
                for (_, offer_id, method), variable in units_bought.items()
                if offers_by_id[offer_id].order_group == group
            ]
            # c5 (BR-BP-6): an order ships free only when placed and its items subtotal at the prices paid, before
            # coupons, reaches the threshold.
            highs.addConstr(highs.qsum(paid) >= float(rule.free_shipping_threshold.amount) * threshold_reached)
            waivers.append(threshold_reached)
        # c5b (BR-BP-12): a used free-shipping coupon also waives the fee.
        highs.addConstr(shipping_waived <= highs.qsum(waivers))


def _add_cashback_constraints(
    highs: highspy.Highs,
    problem: PlanProblem,
    coupons: tuple[Coupon, ...],
    units_bought: dict[AllocationKey, highspy.highs_var],
    order_placed: dict[OrderGroup, highspy.highs_var],
    coupon_used: dict[CouponKey, highspy.highs_var],
    coupon_discount: dict[CouponKey, highspy.highs_var],
    capacities: dict[OfferId, int],
) -> None:
    """Adds cashback[g,r] (rewarded in the objective) and earns[g,r] for every order group and cashback rule of its
    source (§8 constraint 9); the domain picks the portal and recomputes the exact half-up cashback."""
    offers_by_id = {offer.offer_id: offer for offer in problem.offers}
    for group in problem.order_groups():
        rules = problem.cashback_rules_for(group)
        if not rules:
            continue
        paid = [
            float(offers_by_id[offer_id].unit_prices[method].amount) * variable
            for (_, offer_id, method), variable in units_bought.items()
            if offers_by_id[offer_id].order_group == group
        ]
        group_coupons = [coupon for coupon in coupons if coupon.order_group == group]
        group_discounts = [
            coupon_discount[(group, coupon.code)] for coupon in group_coupons if not coupon.is_free_shipping
        ]
        base_terms = paid + [-1.0 * discount for discount in group_discounts]
        portal_earns: list[highspy.highs_var] = []
        for rule in rules:
            rate = float(rule.percent / 100)
            bound = _cashback_bound_of(rule, group, problem, capacities)
            earns = highs.addBinary(obj=0.0)
            cashback = highs.addVariable(lb=0.0, ub=bound, obj=-1.0)
            # c9 (BR-DSC-11): cashback is at most its rate of the items paid minus the order's coupon discounts,
            # shipping excluded.
            highs.addConstr(cashback <= rate * highs.qsum(base_terms))
            # c9b (BR-DSC-11): cashback is earned only on a placed order, within its cap, when the items subtotal
            # before coupons meets the minimum.
            highs.addConstr(earns <= order_placed[group])
            highs.addConstr(cashback <= bound * earns)
            if rule.minimum is not None:
                highs.addConstr(highs.qsum(paid) >= float(rule.minimum.amount) * earns)
            # c9d (BR-DSC-12): a used coupon from outside its provider voids a "void with outside coupons" rule.
            if rule.void_with_outside_coupons:
                for coupon in group_coupons:
                    if coupon.cashback_provider != rule.provider:
                        highs.addConstr(earns + coupon_used[(group, coupon.code)] <= 1)
            if rule.kind is CashbackKind.PORTAL:
                portal_earns.append(earns)
        # c9c (BR-DSC-12): one portal per order; the source's own program stacks with it.
        if len(portal_earns) >= 2:
            highs.addConstr(highs.qsum(portal_earns) <= 1)


def _cashback_bound_of(
    rule: CashbackRule, group: OrderGroup, problem: PlanProblem, capacities: dict[OfferId, int]
) -> float:
    """The cap; an uncapped rule is bounded by its rate of the largest possible order."""
    if rule.cap is not None:
        return float(rule.cap.amount)
    largest_order = sum(
        max(float(price.amount) for price in offer.unit_prices.values()) * capacities[offer.offer_id]
        for offer in problem.offers
        if offer.order_group == group
    )
    return float(rule.percent / 100) * largest_order


def _discount_bound_of(coupon: Coupon, problem: PlanProblem, capacities: dict[OfferId, int]) -> float:
    """The cap or face value; an uncapped percent coupon is bounded by its rate of the largest eligible base."""
    match coupon.discount:
        case AmountOff(amount=amount):
            return float(amount.amount)
        case FreeShipping():
            return 0.0
        case PercentOff(cap=cap) if cap is not None:
            return float(cap.amount)
        case PercentOff(percent=percent):
            largest_eligible_base = sum(
                max(float(problem.coupon_base_price_for(offer, method).amount) for method in offer.unit_prices)
                * capacities[offer.offer_id]
                for offer in problem.offers
                if offer.order_group == coupon.order_group and coupon.covers(offer.product_id)
            )
            return float(percent / 100) * largest_eligible_base


def _capacity_of(offer: Offer, problem: PlanProblem) -> int:
    """An offer with unknown stock and no limit is unlimited; it can never need more than its lines may take with their
    extra units, or the single unit of a useful extra (no line accepts a useful-extra offer)."""
    if offer.available_units is not None:
        return offer.available_units
    line_units = sum(line.quantity.units + line.extra_units_cap for line in problem.lines if line.accepts(offer))
    return line_units or 1


def _solution_of(
    highs: highspy.Highs,
    units_bought: dict[AllocationKey, highspy.highs_var],
    coupon_used: dict[CouponKey, highspy.highs_var],
) -> Result[PlanSolution, SolverFailure]:
    status = highs.getModelStatus()
    if status == highspy.HighsModelStatus.kOptimal:
        return Ok(
            PlanSolution(
                _allocations_of(highs, units_bought),
                proven_optimal=True,
                coupon_uses=_coupon_uses_of(highs, coupon_used),
            )
        )
    if status in (highspy.HighsModelStatus.kInfeasible, highspy.HighsModelStatus.kUnboundedOrInfeasible):
        return Err(NoFeasiblePlan())
    if (
        status == highspy.HighsModelStatus.kTimeLimit
        and highs.getInfo().primal_solution_status == _FEASIBLE_SOLUTION_STATUS
    ):
        return Ok(
            PlanSolution(
                _allocations_of(highs, units_bought),
                proven_optimal=False,
                coupon_uses=_coupon_uses_of(highs, coupon_used),
            )
        )
    return Err(SolverGaveUp(highs.modelStatusToString(status)))


def _allocations_of(
    highs: highspy.Highs, units_bought: dict[AllocationKey, highspy.highs_var]
) -> tuple[Allocation, ...]:
    allocations = [
        Allocation(line_number, offer_id, method, Quantity(units))
        for (line_number, offer_id, method), variable in units_bought.items()
        if (units := round(highs.val(variable))) > 0
    ]
    return tuple(
        sorted(
            allocations,
            key=lambda allocation: (
                allocation.line_number is None,
                allocation.line_number or 0,
                allocation.offer_id,
                allocation.payment_method,
            ),
        )
    )


def _coupon_uses_of(highs: highspy.Highs, coupon_used: dict[CouponKey, highspy.highs_var]) -> tuple[CouponUse, ...]:
    uses = [CouponUse(group, code) for (group, code), variable in coupon_used.items() if highs.val(variable) > 0.5]
    return tuple(sorted(uses, key=lambda use: (use.order_group.sort_key, use.code.value)))
