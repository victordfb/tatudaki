from dataclasses import dataclass
from datetime import datetime

from cava.core.planning.application.commands.create_buy_plan import (
    SOLVER_TIME_LIMIT,
    MissingShippingFees,
    PlanningFailed,
)
from cava.core.planning.application.ports.cashback_catalog import CashbackCatalog
from cava.core.planning.application.ports.coupon_catalog import CouponCatalog
from cava.core.planning.application.ports.offer_catalog import OfferCatalog
from cava.core.planning.application.ports.plan_solver import PlanSolver, SolverGaveUp
from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId
from cava.core.planning.domain.plan_problem import MissingShippingRules, PlanProblem, PlanSolution
from cava.core.planning.domain.shopping_list import ShoppingList
from cava.core.shared_kernel.result import Err, Ok, Result


@dataclass(frozen=True, slots=True)
class PlannedShoppingList:
    buy_plan: BuyPlan
    proven_optimal: bool


class ShoppingListPlanner:
    """Plans a shopping list that already exists: what `CreateBuyPlan` and `ReplanShoppingList` have in common."""

    def __init__(
        self,
        offer_catalog: OfferCatalog,
        coupon_catalog: CouponCatalog,
        cashback_catalog: CashbackCatalog,
        plan_solver: PlanSolver,
    ) -> None:
        self._offer_catalog = offer_catalog
        self._coupon_catalog = coupon_catalog
        self._cashback_catalog = cashback_catalog
        self._plan_solver = plan_solver

    def plan(
        self, shopping_list: ShoppingList, now: datetime, *, include_stale: bool
    ) -> Result[PlannedShoppingList, MissingShippingFees | PlanningFailed]:
        product_ids = shopping_list.product_ids()
        offers = self._offer_catalog.offers_for(product_ids)
        listings_awaiting_review = self._offer_catalog.listings_awaiting_review_for(product_ids)
        order_groups = frozenset(offer.order_group for offer in offers)
        sources = frozenset(group.source for group in order_groups)
        shipping_rules = self._offer_catalog.shipping_rules_for(order_groups)
        pix_rules = self._offer_catalog.pix_rules_for(sources)
        failing_sources = self._offer_catalog.failing_sources_for(sources)
        coupons = self._coupon_catalog.coupons_for(order_groups, now)
        coupon_price_bases = self._coupon_catalog.coupon_price_bases_for(sources)
        cashback_rules = self._cashback_catalog.cashback_rules_for(sources)
        match PlanProblem.build(
            shopping_list.lines,
            offers,
            shipping_rules,
            pix_rules=pix_rules,
            coupons=coupons,
            coupon_price_bases=coupon_price_bases,
            cashback_rules=cashback_rules,
            planned_at=now,
            useful_extras=shopping_list.useful_extras,
            failing_sources=failing_sources,
            include_stale=include_stale,
            deadline=shopping_list.deadline,
        ):
            case Err(MissingShippingRules(groups_without_rules)):
                return Err(MissingShippingFees(tuple(group.display_name for group in groups_without_rules)))
            case Ok(problem):
                pass

        match self._solve(problem):
            case Err(SolverGaveUp(status)):
                return Err(PlanningFailed(status))
            case Ok(solution):
                pass

        buy_plan = BuyPlan.from_solution(
            BuyPlanId.new(), shopping_list, problem, solution, now, listings_awaiting_review=listings_awaiting_review
        )
        return Ok(PlannedShoppingList(buy_plan, solution.proven_optimal))

    def _solve(self, problem: PlanProblem) -> Result[PlanSolution, SolverGaveUp]:
        if not problem.lines:
            return Ok(PlanSolution((), proven_optimal=True))
        return self._plan_solver.solve(problem, SOLVER_TIME_LIMIT)
