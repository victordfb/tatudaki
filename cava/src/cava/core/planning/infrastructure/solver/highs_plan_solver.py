import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from itertools import batched

import highspy

from cava.core.planning.application.ports.plan_solver import SolverGaveUp
from cava.core.planning.domain.cashback import CashbackKind, CashbackRule
from cava.core.planning.domain.coupon import (
    AmountOff,
    Coupon,
    CouponCode,
    CouponMinimumBase,
    FreeShipping,
    PercentOff,
)
from cava.core.planning.domain.offer import FeeCharge, Offer, OfferId
from cava.core.planning.domain.plan_problem import (
    Allocation,
    CouponUse,
    PlanProblem,
    PlanSolution,
    SingleStoreSolution,
)
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, Quantity
from cava.core.shared_kernel.result import Err, Ok, Result

type AllocationKey = tuple[int | None, OfferId, PaymentMethod]  # no line number: a useful extra
type CouponKey = tuple[OrderGroup, CouponCode]

# Prices are integral centavos, so an absolute gap below one centavo makes the optimum exact to the centavo.
_MIP_ABSOLUTE_GAP = 0.005
_FEASIBLE_SOLUTION_STATUS = 2
# Slack on the lowest real total when breaking its ties: absorbs float noise, stays far below one centavo.
_SAME_REAL_TOTAL_TOLERANCE = 0.001
# Share of the budget the primary solves leave for the optimistic solve and for HiGHS stopping slightly late.
_RESERVED_BUDGET_SHARE = 0.1
# Share of the primary time left when the late fallback starts that its two lateness solves may use.
_LATENESS_BUDGET_SHARE = 0.5
# Share of the primary time left when the coverage solves start that they may use together.
_COVERAGE_BUDGET_SHARE = 0.5
# Lines whose order one coverage solve settles: its weights are powers of two, so they stay small enough for floats.
_LINE_ORDER_BLOCK_SIZE = 10


@dataclass(frozen=True, slots=True)
class _NoFeasiblePlan:
    """Proven: no plan covers every line of the solved problem."""


type _SolveFailure = _NoFeasiblePlan | SolverGaveUp


@dataclass(frozen=True, slots=True)
class _SolveBudget:
    """The time all solver passes share, counted from the start of PlanSolver.solve."""

    total_seconds: float
    started_at: float
    monotonic_seconds: Callable[[], float]

    def left_for_primary_solves(self) -> float:
        return self.left_for_optimistic_solve() - self.total_seconds * _RESERVED_BUDGET_SHARE

    def share_for_coverage_solves(self) -> Callable[[], float]:
        """The time left to all coverage solves together, counted from now; the rest is for buying the covered lines."""
        return self._share_of_primary_solves(_COVERAGE_BUDGET_SHARE)

    def share_for_lateness_solves(self) -> Callable[[], float]:
        """The time left to the two lateness solves together, counted from now; the rest is for the real total."""
        return self._share_of_primary_solves(_LATENESS_BUDGET_SHARE)

    def _share_of_primary_solves(self, share: float) -> Callable[[], float]:
        kept_for_later_solves = self.left_for_primary_solves() * (1 - share)
        return lambda: self.left_for_primary_solves() - kept_for_later_solves

    def left_for_optimistic_solve(self) -> float:
        return self.started_at + self.total_seconds - self.monotonic_seconds()


@dataclass(frozen=True, slots=True)
class _PlanModel:
    """The MILP of a problem, its own objective and the variables its solutions are read from."""

    highs: highspy.Highs
    units_bought: dict[AllocationKey, highspy.highs_var]
    order_placed: dict[OrderGroup, highspy.highs_var]
    coupon_used: dict[CouponKey, highspy.highs_var]
    capacities: dict[OfferId, int]
    real_total: highspy.highs_linear_expression

    def units_from(self, offers: Iterable[Offer]) -> highspy.highs_linear_expression:
        offer_ids = {offer.offer_id for offer in offers}
        return self.highs.qsum([variable for key, variable in self.units_bought.items() if key[1] in offer_ids])

    def set_selling(self, offers: Iterable[Offer], *, allowed: bool) -> None:
        offer_ids = {offer.offer_id for offer in offers}
        for (_, offer_id, _), variable in self.units_bought.items():
            if offer_id in offer_ids:
                self.highs.changeColBounds(variable.index, 0.0, float(self.capacities[offer_id]) if allowed else 0.0)


class HighsPlanSolver:
    """Exact MILP over the valid (line, offer, payment method) pairs of §8, paying each placed order with one method,
    choosing the coupons of each placed order and waiving shipping on orders that reach their free-shipping threshold
    or use a free-shipping coupon, and earning the best cashback; both solves minimize the real total (BR-BP-15). The
    plan uses verified coupons only; when unverified coupons exist, another solve
    with the plan's allocations fixed chooses the coupons of the optimistic total (BR-BP-13).

    It may buy units beyond need when they lower the real total. A cheapest plan is then solved again at the same real
    total for the fewest units, which drops extras that save nothing (BR-BP-19), then the fewest orders, then the
    earliest last arrival (BR-BP-17).

    When it is proven that no plan covers every line, a coverage solve leaves out as few lines as possible. When those
    are two or more, further solves choose them so that the first lines of the list are kept, line by line. The rest is
    planned as usual (BR-BP-23). A proven plan also gets its single-store baseline (BR-BP-26).

    With a deadline, only offers arriving on time are sold at first. When that is proven impossible, late offers are
    sold too and the plan has the least maximum lateness, then the fewest late units, then the lowest real total
    (BR-BP-20, BR-BP-21).

    All solves share one time limit, model building included. The primary solves stop at 90% of it, so the optimistic
    one still gets a turn. When time runs out the best valid plan found stands; it may hold an extra that saves nothing
    or lose a tie-break, it may leave out an earlier line than needed, and it may have no single-store baseline.

    Prices become floats only here; the domain recomputes every total and every coupon discount in Decimal from the
    allocations and the coupon uses.
    """

    def __init__(self, monotonic_seconds: Callable[[], float] = time.monotonic) -> None:
        self._monotonic_seconds = monotonic_seconds

    def solve(self, problem: PlanProblem, time_limit: timedelta) -> Result[PlanSolution, SolverGaveUp]:
        budget = _SolveBudget(time_limit.total_seconds(), self._monotonic_seconds(), self._monotonic_seconds)
        match _solve_primary(problem, budget):
            case Err() as failure:
                return failure
            case Ok(primary_solution):
                pass
        if not primary_solution.allocations or len(problem.verified_coupons()) == len(problem.coupons):
            return Ok(primary_solution)
        fixed_units = {
            (each.line_number, each.offer_id, each.payment_method): each.units.units
            for each in primary_solution.allocations
        }
        # The fixed-allocation solve is always feasible; if it fails or no time is left, the optimistic total equals
        # the primary one.
        covered_problem = _without_lines(problem, primary_solution.uncovered_lines)
        optimistic_model = _build_model(covered_problem, covered_problem.coupons, fixed_units)
        match _solve_model(optimistic_model, budget.left_for_optimistic_solve):
            case Ok(optimistic_solution):
                return Ok(replace(primary_solution, optimistic_coupon_uses=optimistic_solution.coupon_uses))
            case Err():
                return Ok(primary_solution)


def _solve_primary(problem: PlanProblem, budget: _SolveBudget) -> Result[PlanSolution, SolverGaveUp]:
    """The best plan covering every line or, only when that is proven impossible, as many lines as possible."""
    if not problem.lines:
        return Ok(PlanSolution((), proven_optimal=True))
    match _solve_covering_every_line(problem, budget):
        case Ok() as solved:
            return solved
        case Err(failure) if isinstance(failure, SolverGaveUp):
            return Err(failure)
        case _:
            pass
    match _solve_coverage(problem, budget.share_for_coverage_solves()):
        case Err() as gave_up:
            return gave_up
        case Ok(coverage):
            pass
    if len(coverage.uncovered_lines) == len(problem.lines):
        return Ok(PlanSolution((), proven_optimal=True, uncovered_lines=coverage.uncovered_lines))
    match _solve_covering_every_line(_without_lines(problem, coverage.uncovered_lines), budget, coverage):
        case Ok() as solved:
            return solved
        case Err(failure) if isinstance(failure, SolverGaveUp):
            return Err(failure)
        case _:
            return Err(SolverGaveUp("the covered lines have no plan"))


@dataclass(frozen=True, slots=True)
class _Coverage:
    uncovered_lines: frozenset[int]
    proven_optimal: bool


_EVERY_LINE = _Coverage(frozenset(), proven_optimal=True)


def _without_lines(problem: PlanProblem, line_numbers: frozenset[int]) -> PlanProblem:
    return problem.without_lines(line_numbers) if line_numbers else problem


def _solve_coverage(problem: PlanProblem, seconds_left: Callable[[], float]) -> Result[_Coverage, SolverGaveUp]:
    """The fewest lines to leave out so that the others can be bought together and, among equally few, the choice that
    keeps the first lines of the list. It is proven optimal only when both are.

    Coupons, shipping and cashback never make a plan impossible, so this model has none of them.
    """
    highs = _new_highs()
    line_skipped = {line.line_number: highs.addBinary() for line in problem.lines}
    model = _build_buying_model(highs, problem, line_skipped=line_skipped)
    last_line = max(line_skipped)
    # Above the sum of any line numbers, so one line fewer always beats the choice of lines. That choice is exact for
    # one line only: the sum of two or more line numbers does not follow the list order.
    line_weight = last_line * (last_line + 1) // 2 + 1
    lines_left_out = highs.qsum([(line_weight - number) * skipped for number, skipped in line_skipped.items()])
    match _solve_model(model, seconds_left, lines_left_out):
        case Ok(solution):
            fewest = _Coverage(_lines_left_out_by(solution, line_skipped), solution.proven_optimal)
        case Err(failure) if isinstance(failure, SolverGaveUp):
            return Err(failure)
        case _:
            return Err(SolverGaveUp("the coverage solve found no solution, but leaving out every line is one"))
    covers_no_line = len(fewest.uncovered_lines) == len(line_skipped)
    if covers_no_line and not fewest.proven_optimal:
        return Err(SolverGaveUp("no time left to find lines that can be bought together"))
    if covers_no_line or not fewest.proven_optimal or len(fewest.uncovered_lines) == 1:
        return Ok(fewest)
    return Ok(_keeping_the_first_lines(model, line_skipped, fewest.uncovered_lines, seconds_left))


def _keeping_the_first_lines(
    model: _PlanModel,
    line_skipped: Mapping[int, highspy.highs_var],
    uncovered_lines: frozenset[int],
    seconds_left: Callable[[], float],
) -> _Coverage:
    """Leaves out as many lines as the given choice, which is proven the fewest, but keeps line 1 if any such choice
    can, then line 2, and so on. It settles the list block by block, fixing each block before the next. A solve that
    ends without proof stops this, and the best choice so far stands as not proven."""
    highs = model.highs
    best = uncovered_lines
    highs.addConstr(highs.qsum(line_skipped.values()) <= len(uncovered_lines))
    settled_left_out = 0
    for block in batched(line_skipped, _LINE_ORDER_BLOCK_SIZE, strict=False):
        # Each line outweighs all later ones of its block together.
        weights = {number: 2**power for power, number in enumerate(reversed(block))}
        if not best.isdisjoint(block):
            block_score = highs.qsum([weight * line_skipped[number] for number, weight in weights.items()])
            match _solve_model(model, seconds_left, block_score):
                case Ok(solution):
                    found = _lines_left_out_by(solution, line_skipped)
                    if not solution.proven_optimal:
                        is_better = _score_of(found, weights) < _score_of(best, weights)
                        return _Coverage(found if is_better else best, proven_optimal=False)
                    best = found
                case Err():
                    return _Coverage(best, proven_optimal=False)
        settled_left_out += len(best.intersection(block))
        if settled_left_out == len(best):
            break
        for number in block:
            fixed = 1.0 if number in best else 0.0
            highs.changeColBounds(line_skipped[number].index, fixed, fixed)
    return _Coverage(best, proven_optimal=True)


def _lines_left_out_by(solution: PlanSolution, line_numbers: Iterable[int]) -> frozenset[int]:
    return frozenset(line_numbers) - {allocation.line_number for allocation in solution.allocations}


def _score_of(uncovered_lines: frozenset[int], weights: Mapping[int, int]) -> int:
    return sum(weight for number, weight in weights.items() if number in uncovered_lines)


def _solve_covering_every_line(
    problem: PlanProblem, budget: _SolveBudget, coverage: _Coverage = _EVERY_LINE
) -> Result[PlanSolution, _SolveFailure]:
    """The best plan for every line of the problem, which holds only the lines of the given coverage."""
    model = _build_model(problem, problem.verified_coupons())
    return _solve_for_least_cost(problem, model, budget).map(
        lambda plan: _with_single_store(
            problem,
            model,
            replace(
                plan,
                proven_optimal=plan.proven_optimal and coverage.proven_optimal,
                uncovered_lines=coverage.uncovered_lines,
            ),
            budget.left_for_primary_solves,
        )
    )


def _solve_for_least_cost(
    problem: PlanProblem, model: _PlanModel, budget: _SolveBudget
) -> Result[PlanSolution, _SolveFailure]:
    """The cheapest plan that arrives on time or, only when that is proven impossible, the least late one."""
    late_offers = [offer for offer in problem.offers if problem.days_late(offer) > 0]
    if not late_offers:
        return _solve_for_real_total(problem, model, problem.offers, budget.left_for_primary_solves)
    if _on_time_offers_may_cover_every_line(problem, model.capacities):
        model.set_selling(late_offers, allowed=False)
        on_time_offers = [offer for offer in problem.offers if problem.days_late(offer) == 0]
        on_time = _solve_for_real_total(problem, model, on_time_offers, budget.left_for_primary_solves)
        if on_time != Err(_NoFeasiblePlan()):
            return on_time
        model.set_selling(late_offers, allowed=True)
    return _solve_for_least_lateness(problem, model, late_offers, budget)


def _on_time_offers_may_cover_every_line(problem: PlanProblem, capacities: Mapping[OfferId, int]) -> bool:
    """False proves that no plan arrives on time. True proves nothing: lines may still compete for units, or need
    different payment methods in one order."""
    return all(
        sum(capacities[offer.offer_id] for offer in problem.candidate_offers_for(line) if problem.days_late(offer) == 0)
        >= line.quantity.units
        for line in problem.lines
    )


def _solve_for_real_total(
    problem: PlanProblem,
    model: _PlanModel,
    sold_offers: Sequence[Offer],
    seconds_left: Callable[[], float],
    real_total: highspy.highs_linear_expression | None = None,
) -> Result[PlanSolution, _SolveFailure]:
    """Minimizes the real total, then breaks its ties. The expression is needed only once another objective has
    replaced the model's own. The offers sold are the ones the model lets this solve buy."""
    return _solve_model(model, seconds_left, real_total).map(
        lambda cheapest: _with_ties_broken(problem, model, sold_offers, cheapest, seconds_left)
    )


def _solve_for_least_lateness(
    problem: PlanProblem, model: _PlanModel, late_offers: list[Offer], budget: _SolveBudget
) -> Result[PlanSolution, _SolveFailure]:
    """Minimizes the maximum lateness, then the late units, then the real total, each within the optimum of the one
    before (BR-BP-21). Once a plan is known, a solve that ends without a better one leaves it standing."""
    highs = model.highs
    left_for_lateness_solves = budget.share_for_lateness_solves()
    days_late_by_offer = {offer.offer_id: problem.days_late(offer) for offer in problem.offers}

    # The lateness solves ignore prices, so without this bound a plan of theirs left standing could hold any extras.
    # It costs no lateness: dropping the extras of a plan leaves it valid.
    needed_units = sum(line.quantity.units for line in problem.lines)
    no_extras = highs.addConstr(highs.qsum(model.units_bought.values()) <= needed_units)

    # An offer v days late sells only when lateness_allowed[v] = 1, and the maximum lateness is at least that v.
    lateness_allowed = {days: highs.addBinary(obj=0.0) for days in sorted({*days_late_by_offer.values()} - {0})}
    for offer in late_offers:
        allowed = lateness_allowed[days_late_by_offer[offer.offer_id]]
        highs.addConstr(model.units_from([offer]) <= model.capacities[offer.offer_id] * allowed)
    maximum_lateness = highs.addVariable(lb=0.0)
    for days, allowed in lateness_allowed.items():
        highs.addConstr(maximum_lateness >= days * allowed)
    match _solve_model(model, left_for_lateness_solves, highs.qsum([maximum_lateness])):
        case Err() as failure:
            return failure
        case Ok(least_late):
            best = least_late

    most_days_late = max(days_late_by_offer[allocation.offer_id] for allocation in best.allocations)
    for days, allowed in lateness_allowed.items():
        fixed = 1.0 if days <= most_days_late else 0.0
        highs.changeColBounds(allowed.index, fixed, fixed)

    def late_units_in(solution: PlanSolution) -> int:
        return sum(each.units.units for each in solution.allocations if days_late_by_offer[each.offer_id] > 0)

    late_units = model.units_from(late_offers)
    lateness_proven = best.proven_optimal
    match _solve_model(model, left_for_lateness_solves, late_units):
        case Ok(fewest_late) if fewest_late.proven_optimal or late_units_in(fewest_late) < late_units_in(best):
            best = fewest_late
            lateness_proven = lateness_proven and fewest_late.proven_optimal
        case _:
            lateness_proven = False

    highs.removeConstr(no_extras)
    highs.addConstr(late_units <= late_units_in(best))
    sold_offers = [offer for offer in problem.offers if days_late_by_offer[offer.offer_id] <= most_days_late]
    match _solve_for_real_total(problem, model, sold_offers, budget.left_for_primary_solves, model.real_total):
        case Ok(cheapest):
            return Ok(replace(cheapest, proven_optimal=lateness_proven and cheapest.proven_optimal))
        case Err():
            return Ok(replace(best, proven_optimal=False))


def _build_model(
    problem: PlanProblem, coupons: tuple[Coupon, ...], fixed_units: Mapping[AllocationKey, int] | None = None
) -> _PlanModel:
    """Builds the MILP with the given coupons; fixed_units, when given, pins every allocation."""
    highs = _new_highs()
    model = _build_buying_model(highs, problem, fixed_units)
    coupon_used, coupon_discount = _add_coupon_constraints(
        highs, problem, coupons, model.units_bought, model.order_placed, model.capacities
    )
    _add_free_shipping_constraints(
        highs, problem, coupons, model.units_bought, model.order_placed, coupon_used, model.capacities
    )
    _add_cashback_constraints(
        highs,
        problem,
        coupons,
        model.units_bought,
        model.order_placed,
        coupon_used,
        coupon_discount,
        model.capacities,
    )
    real_total, _ = highs.getObjective()
    return replace(model, coupon_used=coupon_used, real_total=real_total)


def _new_highs() -> highspy.Highs:
    highs = highspy.Highs()  # type: ignore[no-untyped-call]  # highspy leaves Highs.__init__ unannotated
    highs.silent()
    highs.setOptionValue("mip_rel_gap", 0.0)
    highs.setOptionValue("mip_abs_gap", _MIP_ABSOLUTE_GAP)
    highs.setOptionValue("random_seed", 0)
    return highs


def _build_buying_model(
    highs: highspy.Highs,
    problem: PlanProblem,
    fixed_units: Mapping[AllocationKey, int] | None = None,
    line_skipped: Mapping[int, highspy.highs_var] | None = None,
) -> _PlanModel:
    """Adds what decides whether a plan is possible: units, orders and payment methods (c1 to c4). Its real total has
    only items and shipping. A line with a line_skipped binary is bought unless that binary is 1."""
    capacities = {offer.offer_id: _capacity_of(offer, problem) for offer in problem.offers}
    shipping_rules = {group: problem.shipping_rule_for(group) for group in problem.order_groups()}
    units_bought: dict[AllocationKey, highspy.highs_var] = {}
    offers_by_useful_extra = [problem.candidate_offers_for_extra(extra) for extra in problem.useful_extras]
    candidates: list[tuple[int | None, tuple[Offer, ...]]] = [
        *((line.line_number, problem.candidate_offers_for(line)) for line in problem.lines),
        *((None, offers) for offers in offers_by_useful_extra),
    ]
    for line_number, offers in candidates:
        for offer in offers:
            rule = shipping_rules[offer.order_group]
            unit_fee = float(rule.fee.amount) if rule.charge is FeeCharge.PER_ITEM else 0.0
            for method, price in sorted(offer.unit_prices.items(), key=lambda priced: priced[0].value):
                key = (line_number, offer.offer_id, method)
                lower, upper = (
                    (0, capacities[offer.offer_id])
                    if fixed_units is None
                    else (fixed_units.get(key, 0), fixed_units.get(key, 0))
                )
                units_bought[key] = highs.addIntegral(lb=lower, ub=upper, obj=float(price.amount) + unit_fee)
    order_placed: dict[OrderGroup, highspy.highs_var] = {
        group: highs.addBinary(obj=0.0 if rule.charge is FeeCharge.PER_ITEM else float(rule.fee.amount))
        for group, rule in shipping_rules.items()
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
        needed_units, most_units = line.quantity.units, line.quantity.units + line.extra_units_cap
        if line_skipped is None:
            highs.addConstr(line_units >= needed_units)
            highs.addConstr(line_units <= most_units)
        else:
            skipped = line_skipped[line.line_number]
            highs.addConstr(line_units + needed_units * skipped >= needed_units)
            highs.addConstr(line_units + most_units * skipped <= most_units)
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

    real_total, _ = highs.getObjective()
    return _PlanModel(highs, units_bought, order_placed, {}, capacities, real_total)


def _solve_model(
    model: _PlanModel,
    seconds_left: Callable[[], float],
    objective: highspy.highs_linear_expression | None = None,
) -> Result[PlanSolution, _SolveFailure]:
    """Minimizes the given objective, or the model's own, in the time left."""
    if not _minimize_within(model.highs, seconds_left, objective):
        return Err(SolverGaveUp("no time left to start the solve"))
    return _solution_of(model)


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


def _with_ties_broken(
    problem: PlanProblem,
    model: _PlanModel,
    sold_offers: Sequence[Offer],
    cheapest: PlanSolution,
    seconds_left: Callable[[], float],
) -> PlanSolution:
    """Re-solves the just-solved model at the same real total for the fewest units, then the fewest orders, then the
    earliest last arrival (BR-BP-17, BR-BP-19). The cheapest solution stands when it is not proven optimal, when
    nothing can improve, when no time is left, and when this solve fails or times out without finding a better one."""
    if not cheapest.proven_optimal:
        return cheapest
    arrival_ranks = _arrival_ranks_of(sold_offers)

    def tie_break_score(solution: PlanSolution) -> tuple[int, int, int]:
        units = sum(allocation.units.units for allocation in solution.allocations)
        latest_arrival = max(arrival_ranks[allocation.offer_id] for allocation in solution.allocations)
        return units, len(_order_groups_of(problem, solution)), latest_arrival

    # No plan arrives before the line whose first offer arrives last.
    earliest_last_arrival = max(
        min(
            arrival_ranks[offer.offer_id]
            for offer in problem.candidate_offers_for(line)
            if offer.offer_id in arrival_ranks
        )
        for line in problem.lines
    )
    best_possible_score = (sum(line.quantity.units for line in problem.lines), 1, earliest_last_arrival)
    if tie_break_score(cheapest) <= best_possible_score:
        return cheapest

    highs = model.highs
    lowest_real_total = highs.getObjectiveValue()
    # arrives_after[r] = 1 when something of rank r or later is bought, so their sum is the rank of the last arrival.
    arrives_after = {rank: highs.addBinary() for rank in range(1, max(arrival_ranks.values()) + 1)}
    for rank in list(arrives_after)[1:]:
        highs.addConstr(arrives_after[rank] <= arrives_after[rank - 1])
    for offer in sold_offers:
        if (rank := arrival_ranks[offer.offer_id]) > 0:
            highs.addConstr(model.units_from([offer]) <= model.capacities[offer.offer_id] * arrives_after[rank])
    same_real_total = highs.addConstr(model.real_total <= lowest_real_total + _SAME_REAL_TOTAL_TOLERANCE)

    # Integer weights keep the order strict: the ranks add up to less than one order, and those to less than one unit.
    order_weight = len(arrives_after) + 1
    unit_weight = order_weight * (len(model.order_placed) + 1)
    score = highs.qsum(
        [
            *(unit_weight * variable for variable in model.units_bought.values()),
            *(order_weight * variable for variable in model.order_placed.values()),
            *arrives_after.values(),
        ]
    )
    tie_broken = _solve_model(model, seconds_left, score)

    # Later solves of this model are free of the tie-break: its bound goes, and any arrival is allowed.
    highs.removeConstr(same_real_total)
    for variable in arrives_after.values():
        highs.changeColBounds(variable.index, 1.0, 1.0)
    match tie_broken:
        case Ok(better) if better.proven_optimal or tie_break_score(better) < tie_break_score(cheapest):
            # proven_optimal describes the real total, which the first solve proved.
            return replace(better, proven_optimal=True)
        case _:
            return cheapest


def _arrival_ranks_of(offers: Sequence[Offer]) -> dict[OfferId, int]:
    """0 for the offers arriving first; an unknown arrival counts as later than any date."""
    arrivals = {offer.expected_arrival or date.max for offer in offers}
    rank_by_arrival = {arrival: rank for rank, arrival in enumerate(sorted(arrivals))}
    return {offer.offer_id: rank_by_arrival[offer.expected_arrival or date.max] for offer in offers}


def _order_groups_of(problem: PlanProblem, solution: PlanSolution) -> set[OrderGroup]:
    """Read from the allocations, because order_placed may be 1 on an empty order that costs nothing."""
    return {problem.offer(allocation.offer_id).order_group for allocation in solution.allocations}


def _with_single_store(
    problem: PlanProblem, model: _PlanModel, plan: PlanSolution, seconds_left: Callable[[], float]
) -> PlanSolution:
    """Adds the cheapest single order covering the same lines, under the plan's lateness limits (BR-BP-26). It stays
    unknown when the plan or that order is not proven optimal, because an unproven one would overstate the saving."""
    if not plan.proven_optimal:
        return plan
    if len(_order_groups_of(problem, plan)) == 1:
        return replace(plan, single_store=SingleStoreSolution(plan.allocations, plan.coupon_uses))
    if not any(_may_cover_every_line(problem, model.capacities, group) for group in model.order_placed):
        return plan
    model.highs.addConstr(model.highs.qsum(model.order_placed.values()) <= 1)
    match _solve_model(model, seconds_left, model.real_total):
        case Ok(single_store) if single_store.proven_optimal:
            return replace(plan, single_store=SingleStoreSolution(single_store.allocations, single_store.coupon_uses))
        case _:
            return plan


def _may_cover_every_line(problem: PlanProblem, capacities: Mapping[OfferId, int], order_group: OrderGroup) -> bool:
    """False proves that the order group cannot sell every line; True proves nothing, as for on-time offers."""
    return all(
        sum(
            capacities[offer.offer_id]
            for offer in problem.candidate_offers_for(line)
            if offer.order_group == order_group
        )
        >= line.quantity.units
        for line in problem.lines
    )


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
    capacities: Mapping[OfferId, int],
) -> None:
    """Adds shipping_waived[g] for every group with a fee to waive by its threshold or a free-shipping coupon (§8
    constraint 5); a per-item fee waives a continuous amount that follows the order's units."""
    offers_by_id = {offer.offer_id: offer for offer in problem.offers}
    list_most_units = sum(line.quantity.units + line.extra_units_cap for line in problem.lines) + len(
        problem.useful_extras
    )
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
        fee = float(rule.fee.amount)
        per_item = rule.charge is FeeCharge.PER_ITEM
        shipping_waived = highs.addBinary(obj=0.0 if per_item else -fee)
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
        if not per_item:
            continue
        group_capacity = sum(capacities[offer.offer_id] for offer in problem.offers if offer.order_group == group)
        most_units = min(group_capacity, list_most_units)
        group_units = highs.qsum(
            variable
            for (_, offer_id, _), variable in units_bought.items()
            if offers_by_id[offer_id].order_group == group
        )
        waived_amount = highs.addVariable(lb=0.0, obj=-1.0)
        highs.addConstr(waived_amount <= fee * group_units)
        highs.addConstr(waived_amount <= fee * most_units * shipping_waived)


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


def _solution_of(model: _PlanModel) -> Result[PlanSolution, _SolveFailure]:
    highs = model.highs
    status = highs.getModelStatus()
    if status == highspy.HighsModelStatus.kOptimal:
        return Ok(
            PlanSolution(
                _allocations_of(highs, model.units_bought),
                proven_optimal=True,
                coupon_uses=_coupon_uses_of(highs, model.coupon_used),
            )
        )
    if status in (highspy.HighsModelStatus.kInfeasible, highspy.HighsModelStatus.kUnboundedOrInfeasible):
        return Err(_NoFeasiblePlan())
    if (
        status == highspy.HighsModelStatus.kTimeLimit
        and highs.getInfo().primal_solution_status == _FEASIBLE_SOLUTION_STATUS
    ):
        return Ok(
            PlanSolution(
                _allocations_of(highs, model.units_bought),
                proven_optimal=False,
                coupon_uses=_coupon_uses_of(highs, model.coupon_used),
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
