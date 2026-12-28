import logging
from collections import Counter
from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime

from cava.core.planning.application.commands.create_buy_plan import (
    SOLVER_TIME_LIMIT,
    BuyPlanCreated,
    CreateBuyPlan,
    CreateBuyPlanError,
    InvalidShoppingList,
    ItemIdentifiers,
    LineResolution,
    MissingShippingFees,
    PlanningFailed,
    ShoppingListLine,
)
from cava.core.planning.application.ports.buy_plan_repository import BuyPlanRepository
from cava.core.planning.application.ports.cashback_catalog import CashbackCatalog
from cava.core.planning.application.ports.coupon_catalog import CouponCatalog
from cava.core.planning.application.ports.offer_catalog import OfferCatalog
from cava.core.planning.application.ports.plan_solver import PlanSolver, SolverGaveUp
from cava.core.planning.application.ports.product_resolver import LineProducts, ProductResolver
from cava.core.planning.application.ports.shipping_quoter import PlannedBasket, ShippingQuoter
from cava.core.planning.application.ports.shopping_list_repository import ShoppingListRepository
from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId
from cava.core.planning.domain.offer import OfferId
from cava.core.planning.domain.plan_problem import MissingShippingRules, PlanProblem, PlanSolution
from cava.core.planning.domain.shopping_list import (
    LineDraft,
    ShoppingList,
    ShoppingListId,
    UsefulExtraDraft,
    shopping_list_problems,
)
from cava.core.planning.domain.source_shipping import QuotedShipping
from cava.core.planning.domain.values import OrderGroup, PlanningMode
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result

MAX_QUOTE_ROUNDS = 3  # so a plan is solved at most 4 times (Q48 D6)

_logger = logging.getLogger(__name__)


class CreateBuyPlanHandler:
    def __init__(
        self,
        shopping_lists: ShoppingListRepository,
        buy_plans: BuyPlanRepository,
        offer_catalog: OfferCatalog,
        coupon_catalog: CouponCatalog,
        cashback_catalog: CashbackCatalog,
        plan_solver: PlanSolver,
        product_resolver: ProductResolver,
        clock: Clock,
        shipping_quoter: ShippingQuoter | None = None,
    ) -> None:
        self._shipping_quoter = shipping_quoter
        self._shopping_lists = shopping_lists
        self._buy_plans = buy_plans
        self._offer_catalog = offer_catalog
        self._coupon_catalog = coupon_catalog
        self._cashback_catalog = cashback_catalog
        self._plan_solver = plan_solver
        self._product_resolver = product_resolver
        self._clock = clock

    def handle(self, request: CreateBuyPlan) -> Result[BuyPlanCreated, CreateBuyPlanError]:
        now = self._clock.now()
        mode = PlanningMode(request.mode)
        drafts = [_draft_of(line) for line in request.lines]
        useful_extras = [UsefulExtraDraft(extra.label, extra.accepted_products) for extra in request.useful_extras]
        items_by_line = {
            number: line.accepted_items for number, line in enumerate(request.lines, 1) if line.accepted_items
        }
        # Resolving creates products, so an invalid request must stop before it.
        problems = shopping_list_problems(request.list_name, drafts, useful_extras, items_by_line.keys())
        if problems:
            return Err(InvalidShoppingList(problems))
        products_by_line = self._resolve(items_by_line)
        match ShoppingList.create(
            ShoppingListId.new(),
            request.list_name,
            mode,
            [
                _with_products(draft, products_by_line[number]) if number in products_by_line else draft
                for number, draft in enumerate(drafts, start=1)
            ],
            now,
            useful_extras=useful_extras,
            deadline=request.deadline,
        ):
            case Err(rejected):
                return Err(InvalidShoppingList(rejected.problems))
            case Ok(shopping_list):
                pass

        product_ids = shopping_list.product_ids()
        listings_awaiting_review = self._offer_catalog.listings_awaiting_review_for(product_ids)
        match self._problem_for(request, shopping_list, now, {}):
            case Err(missing_fees):
                return Err(missing_fees)
            case Ok(problem):
                pass

        match self._solve(problem):
            case Err(SolverGaveUp(status)):
                return Err(PlanningFailed(status))
            case Ok(solution):
                pass

        match self._requoted(request, shopping_list, now, problem, solution):
            case Err(error):
                return Err(error)
            case Ok((problem, solution)):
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
                tuple(_resolution_of(number, products) for number, products in products_by_line.items()),
            )
        )

    def _resolve(self, items_by_line: Mapping[int, tuple[ItemIdentifiers, ...]]) -> dict[int, LineProducts]:
        if not items_by_line:
            return {}
        resolved = self._product_resolver.resolve(tuple(items_by_line.values()))
        return dict(zip(items_by_line, resolved, strict=True))

    def _problem_for(
        self,
        request: CreateBuyPlan,
        shopping_list: ShoppingList,
        now: datetime,
        quotes: Mapping[OrderGroup, QuotedShipping],
    ) -> Result[PlanProblem, MissingShippingFees]:
        offers = self._offer_catalog.offers_for(shopping_list.product_ids(), quotes)
        order_groups = frozenset(offer.order_group for offer in offers)
        sources = frozenset(group.source for group in order_groups)
        match PlanProblem.build(
            shopping_list.lines,
            offers,
            self._offer_catalog.shipping_rules_for(order_groups, quotes),
            pix_rules=self._offer_catalog.pix_rules_for(sources),
            coupons=self._coupon_catalog.coupons_for(order_groups, now),
            coupon_price_bases=self._coupon_catalog.coupon_price_bases_for(sources),
            cashback_rules=self._cashback_catalog.cashback_rules_for(sources),
            planned_at=now,
            useful_extras=shopping_list.useful_extras,
            failing_sources=self._offer_catalog.failing_sources_for(sources),
            include_stale=request.include_stale,
            deadline=shopping_list.deadline,
        ):
            case Err(MissingShippingRules(groups_without_rules)):
                return Err(MissingShippingFees(tuple(group.display_name for group in groups_without_rules)))
            case Ok(problem):
                return Ok(problem)

    def _requoted(
        self,
        request: CreateBuyPlan,
        shopping_list: ShoppingList,
        now: datetime,
        problem: PlanProblem,
        solution: PlanSolution,
    ) -> Result[tuple[PlanProblem, PlanSolution], CreateBuyPlanError]:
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
            match self._problem_for(request, shopping_list, now, quotes):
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


def _draft_of(line: ShoppingListLine) -> LineDraft:
    return LineDraft(
        line.label, line.quantity, line.accepted_products, line.used_allowed, line.refs, line.extra_units_cap
    )


def _with_products(draft: LineDraft, products: LineProducts) -> LineDraft:
    return replace(draft, accepted_products=products.product_ids, rejection=products.rejection)


def _resolution_of(line_number: int, products: LineProducts) -> LineResolution:
    return LineResolution(
        line_number=line_number,
        accepted_products=products.product_ids,
        created_products=products.created_product_ids,
        rejection=None if products.rejection is None else products.rejection.value,
        rejection_detail=products.rejection_detail,
        ignored_codes=products.ignored_codes,
    )
