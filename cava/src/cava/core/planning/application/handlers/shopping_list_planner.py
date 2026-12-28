import logging
from collections import Counter
from collections.abc import Mapping, Set
from dataclasses import dataclass, replace
from datetime import datetime

from cava.core.planning.application.commands.create_buy_plan import (
    SOLVER_TIME_LIMIT,
    MissingShippingFees,
    PlanningFailed,
)
from cava.core.planning.application.ports.cashback_catalog import CashbackCatalog
from cava.core.planning.application.ports.coupon_catalog import CouponCatalog
from cava.core.planning.application.ports.offer_catalog import OfferCatalog
from cava.core.planning.application.ports.offer_refresher import REFRESH_AFTER, OfferRefresher
from cava.core.planning.application.ports.plan_solver import PlanSolver, SolverGaveUp
from cava.core.planning.application.ports.shipping_quoter import PlannedBasket, ShippingQuoter
from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId
from cava.core.planning.domain.coupon import CouponCode
from cava.core.planning.domain.offer import OfferId
from cava.core.planning.domain.plan_problem import MissingShippingRules, PlanProblem, PlanSolution
from cava.core.planning.domain.shopping_list import ShoppingList
from cava.core.planning.domain.source_shipping import QuotedShipping
from cava.core.planning.domain.values import OrderGroup
from cava.core.shared_kernel.result import Err, Ok, Result

MAX_QUOTE_ROUNDS = 3  # so a plan is solved at most 4 times (Q48 D6)

type UsageKey = tuple[str, CouponCode]  # a source and a code: the scope of a single-use coupon (BR-DSC-9)

_logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PlannedShoppingList:
    buy_plan: BuyPlan
    proven_optimal: bool
    problem: PlanProblem


class ShoppingListPlanner:
    """Plans a shopping list that already exists: what `CreateBuyPlan` and `ReplanShoppingList` have in common."""

    def __init__(
        self,
        offer_catalog: OfferCatalog,
        coupon_catalog: CouponCatalog,
        cashback_catalog: CashbackCatalog,
        plan_solver: PlanSolver,
        shipping_quoter: ShippingQuoter | None = None,
        offer_refresher: OfferRefresher | None = None,
    ) -> None:
        self._shipping_quoter = shipping_quoter
        self._offer_refresher = offer_refresher
        self._offer_catalog = offer_catalog
        self._coupon_catalog = coupon_catalog
        self._cashback_catalog = cashback_catalog
        self._plan_solver = plan_solver

    def plan(
        self,
        shopping_list: ShoppingList,
        now: datetime,
        *,
        include_stale: bool,
        used_coupons: Set[UsageKey] = frozenset(),
        refresh: bool = False,
    ) -> Result[PlannedShoppingList, MissingShippingFees | PlanningFailed]:
        """`used_coupons`: single-use coupons a recorded purchase already spent are not offered (BR-DSC-9).

        `refresh`: the stale open listings of the products are read again first (BR-BP-28)."""
        failed_sources = self._refreshed(shopping_list, now) if refresh else None
        product_ids = shopping_list.product_ids()
        listings_awaiting_review = self._offer_catalog.listings_awaiting_review_for(product_ids)
        match self._problem_for(shopping_list, now, include_stale, {}, used_coupons):
            case Err(missing_fees):
                return Err(missing_fees)
            case Ok(problem):
                pass

        match self._solve(problem):
            case Err(SolverGaveUp(status)):
                return Err(PlanningFailed(status))
            case Ok(solution):
                pass

        match self._requoted(shopping_list, now, include_stale, problem, solution, used_coupons):
            case Err(error):
                return Err(error)
            case Ok((problem, solution)):
                pass

        buy_plan = BuyPlan.from_solution(
            BuyPlanId.new(), shopping_list, problem, solution, now, listings_awaiting_review=listings_awaiting_review
        )
        buy_plan = replace(buy_plan, refresh_failed_sources=failed_sources)
        return Ok(PlannedShoppingList(buy_plan, solution.proven_optimal, problem))

    def _refreshed(self, shopping_list: ShoppingList, now: datetime) -> tuple[str, ...] | None:
        """The sources that could not be read again; None when nothing was attempted. Never raises (BR-BP-28)."""
        if self._offer_refresher is None:
            return None
        try:
            refresh = self._offer_refresher.refresh(shopping_list.product_ids(), REFRESH_AFTER, now)
        except Exception:
            _logger.exception("Refreshing the offers before planning failed; the plan is made with what is stored")
            return None
        return refresh.failed_sources if refresh.attempted else None

    def _problem_for(
        self,
        shopping_list: ShoppingList,
        now: datetime,
        include_stale: bool,
        quotes: Mapping[OrderGroup, QuotedShipping],
        used_coupons: Set[UsageKey],
    ) -> Result[PlanProblem, MissingShippingFees]:
        offers = self._offer_catalog.offers_for(shopping_list.product_ids(), quotes)
        order_groups = frozenset(offer.order_group for offer in offers)
        sources = frozenset(group.source for group in order_groups)
        coupons = tuple(
            coupon
            for coupon in self._coupon_catalog.coupons_for(order_groups, now)
            if coupon.multi_use or coupon.usage_key not in used_coupons
        )
        match PlanProblem.build(
            shopping_list.lines,
            offers,
            self._offer_catalog.shipping_rules_for(order_groups, quotes),
            pix_rules=self._offer_catalog.pix_rules_for(sources),
            coupons=coupons,
            coupon_price_bases=self._coupon_catalog.coupon_price_bases_for(sources),
            cashback_rules=self._cashback_catalog.cashback_rules_for(sources),
            planned_at=now,
            useful_extras=shopping_list.useful_extras,
            failing_sources=self._offer_catalog.failing_sources_for(sources),
            include_stale=include_stale,
            deadline=shopping_list.deadline,
        ):
            case Err(MissingShippingRules(groups_without_rules)):
                return Err(MissingShippingFees(tuple(group.display_name for group in groups_without_rules)))
            case Ok(problem):
                return Ok(problem)

    def _requoted(
        self,
        shopping_list: ShoppingList,
        now: datetime,
        include_stale: bool,
        problem: PlanProblem,
        solution: PlanSolution,
        used_coupons: Set[UsageKey],
    ) -> Result[tuple[PlanProblem, PlanSolution], MissingShippingFees | PlanningFailed]:
        """Quotes the baskets of the solution and solves again until the quotes stop changing, up to
        `MAX_QUOTE_ROUNDS` rounds; the quotes carried from earlier rounds stay as fee hints (Q48 D6, D7).

        A source with a group that the quoter did not answer is not asked again in this call (Q48 D9).
        """
        if self._shipping_quoter is None:
            return Ok((problem, solution))
        quotes: dict[OrderGroup, QuotedShipping] = {}
        given_up_sources: set[str] = set()
        for _ in range(MAX_QUOTE_ROUNDS):
            baskets = [
                basket for basket in _baskets_of(problem, solution) if basket.order_group.source not in given_up_sources
            ]
            if not baskets:
                return Ok((problem, solution))
            answers = self._shipping_quoter.quote(baskets)
            given_up_sources.update(
                basket.order_group.source for basket in baskets if basket.order_group not in answers
            )
            if all(quotes.get(group) == quote for group, quote in answers.items()):
                return Ok((problem, solution))
            quotes.update(answers)
            match self._problem_for(shopping_list, now, include_stale, quotes, used_coupons):
                case Err(missing_fees):
                    return Err(missing_fees)
                case Ok(problem):
                    pass
            match self._solve(problem):
                case Err(SolverGaveUp(status)):
                    return Err(PlanningFailed(status))
                case Ok(solution):
                    pass
        _logger.warning(
            "The shipping quotes did not settle after %d rounds; the last solution is kept", MAX_QUOTE_ROUNDS
        )
        return Ok((problem, solution))

    def _solve(self, problem: PlanProblem) -> Result[PlanSolution, SolverGaveUp]:
        if not problem.lines:
            return Ok(PlanSolution((), proven_optimal=True))
        return self._plan_solver.solve(problem, SOLVER_TIME_LIMIT)


def _baskets_of(problem: PlanProblem, solution: PlanSolution) -> list[PlannedBasket]:
    """What the solution buys from each order group, extras included, in the groups' display order."""
    units_by_group: dict[OrderGroup, Counter[OfferId]] = {}
    for allocation in solution.allocations:
        group = problem.offer(allocation.offer_id).order_group
        units_by_group.setdefault(group, Counter())[allocation.offer_id] += allocation.units.units
    return [
        PlannedBasket(group, tuple(sorted(units.items(), key=lambda item: item[0].value)))
        for group, units in sorted(units_by_group.items(), key=lambda entry: entry[0].sort_key)
        if units
    ]
