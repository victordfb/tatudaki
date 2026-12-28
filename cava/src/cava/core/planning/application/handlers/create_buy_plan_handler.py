from collections.abc import Mapping
from dataclasses import replace

from cava.core.planning.application.commands.create_buy_plan import (
    BuyPlanCreated,
    CreateBuyPlan,
    CreateBuyPlanError,
    InvalidShoppingList,
    ItemIdentifiers,
    LineResolution,
    ShoppingListLine,
)
from cava.core.planning.application.handlers.shopping_list_planner import MAX_QUOTE_ROUNDS, ShoppingListPlanner
from cava.core.planning.application.ports.buy_plan_repository import BuyPlanRepository
from cava.core.planning.application.ports.cashback_catalog import CashbackCatalog
from cava.core.planning.application.ports.coupon_catalog import CouponCatalog
from cava.core.planning.application.ports.offer_catalog import OfferCatalog
from cava.core.planning.application.ports.offer_refresher import OfferRefresher
from cava.core.planning.application.ports.plan_solver import PlanSolver
from cava.core.planning.application.ports.product_resolver import LineProducts, ProductResolver
from cava.core.planning.application.ports.shipping_quoter import ShippingQuoter
from cava.core.planning.application.ports.shopping_list_repository import ShoppingListRepository
from cava.core.planning.domain.shopping_list import (
    LineDraft,
    ShoppingList,
    ShoppingListId,
    UsefulExtraDraft,
    shopping_list_problems,
)
from cava.core.planning.domain.values import PlanningMode
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result

__all__ = ["MAX_QUOTE_ROUNDS", "CreateBuyPlanHandler"]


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
        offer_refresher: OfferRefresher | None = None,
    ) -> None:
        self._shopping_lists = shopping_lists
        self._buy_plans = buy_plans
        self._planner = ShoppingListPlanner(
            offer_catalog, coupon_catalog, cashback_catalog, plan_solver, shipping_quoter, offer_refresher
        )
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

        match self._planner.plan(
            shopping_list, now, include_stale=request.include_stale, refresh=mode is PlanningMode.PURCHASE
        ):
            case Err(planning_error):
                return Err(planning_error)
            case Ok(planned):
                buy_plan = planned.buy_plan

        # Saved only after a successful solve, even when nothing can be bought: the list, then the plan. There is no
        # unit of work until the outbox (M7).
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
                planned.proven_optimal,
                tuple(_resolution_of(number, products) for number, products in products_by_line.items()),
            )
        )

    def _resolve(self, items_by_line: Mapping[int, tuple[ItemIdentifiers, ...]]) -> dict[int, LineProducts]:
        if not items_by_line:
            return {}
        resolved = self._product_resolver.resolve(tuple(items_by_line.values()))
        return dict(zip(items_by_line, resolved, strict=True))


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
