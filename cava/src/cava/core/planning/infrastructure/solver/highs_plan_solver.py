from datetime import timedelta

import highspy

from cava.core.planning.application.ports.plan_solver import NoFeasiblePlan, SolverFailure, SolverGaveUp
from cava.core.planning.domain.offer import Offer, OfferId
from cava.core.planning.domain.plan_problem import Allocation, PlanProblem, PlanSolution
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, Quantity
from cava.core.shared_kernel.result import Err, Ok, Result

type AllocationKey = tuple[int, OfferId, PaymentMethod]

# Prices are integral centavos, so an absolute gap below one centavo makes the optimum exact to the centavo.
_MIP_ABSOLUTE_GAP = 0.005
_FEASIBLE_SOLUTION_STATUS = 2


class HighsPlanSolver:
    """Exact MILP over the valid (line, offer, payment method) pairs of §8, paying each placed order with one method.

    Prices become floats only here; the domain recomputes every total in Decimal from the allocations.
    """

    def solve(self, problem: PlanProblem, time_limit: timedelta) -> Result[PlanSolution, SolverFailure]:
        highs = highspy.Highs()  # type: ignore[no-untyped-call]  # highspy leaves Highs.__init__ unannotated
        highs.silent()
        highs.setOptionValue("time_limit", time_limit.total_seconds())
        highs.setOptionValue("mip_rel_gap", 0.0)
        highs.setOptionValue("mip_abs_gap", _MIP_ABSOLUTE_GAP)
        highs.setOptionValue("random_seed", 0)

        capacities = {offer.offer_id: _capacity_of(offer, problem) for offer in problem.offers}
        units_bought: dict[AllocationKey, highspy.highs_var] = {}
        for line in problem.lines:
            for offer in problem.candidate_offers_for(line):
                for method, price in sorted(offer.unit_prices.items(), key=lambda priced: priced[0].value):
                    units_bought[(line.line_number, offer.offer_id, method)] = highs.addIntegral(
                        lb=0, ub=capacities[offer.offer_id], obj=float(price.amount)
                    )
        order_placed: dict[OrderGroup, highspy.highs_var] = {
            group: highs.addBinary(obj=float(problem.shipping_fee_for(group).amount))
            for group in problem.order_groups()
        }
        methods_by_group: dict[OrderGroup, list[PaymentMethod]] = {
            group: sorted(
                {method for offer in problem.offers if offer.order_group == group for method in offer.unit_prices},
                key=lambda method: method.value,
            )
            for group in problem.order_groups()
        }
        payment_method_chosen: dict[tuple[OrderGroup, PaymentMethod], highspy.highs_var] = {
            (group, method): highs.addBinary(obj=0.0)
            for group, methods in methods_by_group.items()
            for method in methods
        }

        # c1 (BR-BP-1): every line receives at least its quantity.
        for line in problem.lines:
            line_units = [variable for key, variable in units_bought.items() if key[0] == line.line_number]
            highs.addConstr(highs.qsum(line_units) >= line.quantity.units)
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

        highs.minimize()
        return _solution_of(highs, units_bought)


def _capacity_of(offer: Offer, problem: PlanProblem) -> int:
    """An offer with unknown stock and no limit is unlimited; it can never need more than its lines demand."""
    if offer.available_units is not None:
        return offer.available_units
    return sum(line.quantity.units for line in problem.lines if offer in problem.candidate_offers_for(line))


def _solution_of(
    highs: highspy.Highs, units_bought: dict[AllocationKey, highspy.highs_var]
) -> Result[PlanSolution, SolverFailure]:
    status = highs.getModelStatus()
    if status == highspy.HighsModelStatus.kOptimal:
        return Ok(PlanSolution(_allocations_of(highs, units_bought), proven_optimal=True))
    if status in (highspy.HighsModelStatus.kInfeasible, highspy.HighsModelStatus.kUnboundedOrInfeasible):
        return Err(NoFeasiblePlan())
    if (
        status == highspy.HighsModelStatus.kTimeLimit
        and highs.getInfo().primal_solution_status == _FEASIBLE_SOLUTION_STATUS
    ):
        return Ok(PlanSolution(_allocations_of(highs, units_bought), proven_optimal=False))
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
            allocations, key=lambda allocation: (allocation.line_number, allocation.offer_id, allocation.payment_method)
        )
    )
