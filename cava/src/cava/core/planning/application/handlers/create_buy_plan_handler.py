from cava.core.planning.application.commands.create_buy_plan import (
    SOLVER_TIME_LIMIT,
    BuyPlanCreated,
    CreateBuyPlan,
    CreateBuyPlanError,
    InvalidShoppingList,
    MissingShippingFees,
    PlanningFailed,
)
from cava.core.planning.application.ports.buy_plan_repository import BuyPlanRepository
from cava.core.planning.application.ports.cashback_catalog import CashbackCatalog
from cava.core.planning.application.ports.coupon_catalog import CouponCatalog
from cava.core.planning.application.ports.offer_catalog import OfferCatalog
from cava.core.planning.application.ports.plan_solver import PlanSolver, SolverGaveUp
from cava.core.planning.application.ports.shopping_list_repository import ShoppingListRepository
from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId
from cava.core.planning.domain.plan_problem import MissingShippingRules, PlanProblem, PlanSolution
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId, UsefulExtraDraft
from cava.core.planning.domain.values import PlanningMode
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result


class CreateBuyPlanHandler:
    def __init__(
        self,
        shopping_lists: ShoppingListRepository,
        buy_plans: BuyPlanRepository,
        offer_catalog: OfferCatalog,
        coupon_catalog: CouponCatalog,
        cashback_catalog: CashbackCatalog,
        plan_solver: PlanSolver,
        clock: Clock,
    ) -> None:
        self._shopping_lists = shopping_lists
        self._buy_plans = buy_plans
        self._offer_catalog = offer_catalog
        self._coupon_catalog = coupon_catalog
        self._cashback_catalog = cashback_catalog
        self._plan_solver = plan_solver
        self._clock = clock

    def handle(self, request: CreateBuyPlan) -> Result[BuyPlanCreated, CreateBuyPlanError]:
        now = self._clock.now()
        match ShoppingList.create(
            ShoppingListId.new(),
            request.list_name,
            PlanningMode(request.mode),
            [
                LineDraft(
                    line.label,
                    line.quantity,
                    line.accepted_products,
                    line.used_allowed,
                    line.refs,
                    line.extra_units_cap,
                )
                for line in request.lines
            ],
            now,
            useful_extras=[UsefulExtraDraft(extra.label, extra.accepted_products) for extra in request.useful_extras],
            deadline=request.deadline,
        ):
            case Err(rejected):
                return Err(InvalidShoppingList(rejected.problems))
            case Ok(shopping_list):
                pass

        product_ids = shopping_list.product_ids()
        offers = self._offer_catalog.offers_for(product_ids)
        listings_awaiting_review = self._offer_catalog.listings_awaiting_review_for(product_ids)
        order_groups = frozenset(offer.order_group for offer in offers)
        sources = frozenset(group.source for group in order_groups)
        shipping_rules = self._offer_catalog.shipping_rules_for(order_groups)
        pix_rules = self._offer_catalog.pix_rules_for(sources)
        failing_sources = self._offer_catalog.failing_sources_for(sources)
        coupons = self._coupon_catalog.coupons_for(order_groups)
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
            include_stale=request.include_stale,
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

        # Saved only after a successful solve, even when nothing can be bought: the list, then the plan. There is no
        # unit of work until the outbox (M7).
        buy_plan = BuyPlan.from_solution(
            BuyPlanId.new(), shopping_list, problem, solution, now, listings_awaiting_review=listings_awaiting_review
        )
        self._shopping_lists.add(shopping_list)
        self._buy_plans.add(buy_plan)
        return Ok(
            BuyPlanCreated(
                buy_plan.buy_plan_id.value,
                shopping_list.shopping_list_id.value,
                buy_plan.pay_now,
                buy_plan.cashback,
                buy_plan.real_total,
                buy_plan.deadline_met,
                buy_plan.is_complete,
                solution.proven_optimal,
            )
        )

    def _solve(self, problem: PlanProblem) -> Result[PlanSolution, SolverGaveUp]:
        if not problem.lines:
            return Ok(PlanSolution((), proven_optimal=True))
        return self._plan_solver.solve(problem, SOLVER_TIME_LIMIT)
