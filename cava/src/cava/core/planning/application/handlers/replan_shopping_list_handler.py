from dataclasses import replace

from cava.core.planning.application.commands.replan_shopping_list import (
    ReplanShoppingList,
    ReplanShoppingListError,
    ShoppingListNotReplannable,
    ShoppingListReplanned,
    UnknownShoppingList,
)
from cava.core.planning.application.handlers.plan_reporting import report_current_plan
from cava.core.planning.application.handlers.shopping_list_planner import ShoppingListPlanner
from cava.core.planning.application.ports.buy_plan_repository import BuyPlanRepository
from cava.core.planning.application.ports.plan_alerts import PlanAlerts
from cava.core.planning.application.ports.recorded_purchases import PurchaseListState, RecordedPurchases
from cava.core.planning.application.ports.shopping_list_repository import ShoppingListRepository
from cava.core.planning.domain.buy_plan import BuyPlan
from cava.core.planning.domain.plan_versions import PlanHistory, version_reasons
from cava.core.planning.domain.shopping_list import ShoppingList, ShoppingListId
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result


class ReplanShoppingListHandler:
    def __init__(
        self,
        shopping_lists: ShoppingListRepository,
        buy_plans: BuyPlanRepository,
        planner: ShoppingListPlanner,
        clock: Clock,
        recorded_purchases: RecordedPurchases | None = None,
        plan_alerts: PlanAlerts | None = None,
    ) -> None:
        self._shopping_lists = shopping_lists
        self._buy_plans = buy_plans
        self._planner = planner
        self._clock = clock
        self._recorded_purchases = recorded_purchases
        self._plan_alerts = plan_alerts

    def handle(self, request: ReplanShoppingList) -> Result[ShoppingListReplanned, ReplanShoppingListError]:
        shopping_list = self._shopping_lists.get(ShoppingListId(request.shopping_list_id))
        if shopping_list is None:
            return Err(UnknownShoppingList(request.shopping_list_id))
        to_buy = False
        if self._recorded_purchases is not None:
            tracking = self._recorded_purchases.tracking_of(shopping_list.shopping_list_id)
            if tracking.state is PurchaseListState.DISMISSED:
                return Err(ShoppingListNotReplannable(request.shopping_list_id, "dismissed"))
            if tracking.is_frozen:
                return Err(ShoppingListNotReplannable(request.shopping_list_id, "frozen"))
            to_buy = tracking.state is PurchaseListState.TO_BUY
        # Never stale data: the plan is for a schedule, not for a person who accepted it. Never a refresh either: the
        # run has just collected (BR-BP-28).
        match self._planner.plan(shopping_list, self._clock.now(), include_stale=False):
            case Err(planning_error):
                return Err(planning_error)
            case Ok(planned):
                pass
        candidate = planned.buy_plan
        history = PlanHistory(self._buy_plans.list_for(shopping_list.shopping_list_id))
        current = history.current
        if not to_buy or current is None:
            self._buy_plans.add(candidate)
            return Ok(_replanned(shopping_list, candidate, planned.proven_optimal, len(history.plans) + 1))

        current_version = history.version_of(current.buy_plan_id)
        reasons = tuple(reason.value for reason in version_reasons(current, candidate, planned.problem))
        if not reasons:
            report_current_plan(self._plan_alerts, shopping_list, current, current_version, "checked")
            proven_optimal = planned.proven_optimal if current.proven_optimal is None else current.proven_optimal
            return Ok(_replanned(shopping_list, current, proven_optimal, current_version, new_version=False))

        kept = replace(candidate, version_reasons=reasons)
        self._buy_plans.add(kept)
        report_current_plan(
            self._plan_alerts,
            shopping_list,
            kept,
            current_version + 1,
            "new_version",
            previous=current,
            previous_version=current_version,
            reasons=reasons,
        )
        return Ok(_replanned(shopping_list, kept, planned.proven_optimal, current_version + 1, reasons))


def _replanned(
    shopping_list: ShoppingList,
    plan: BuyPlan,
    proven_optimal: bool,
    version: int,
    reasons: tuple[str, ...] = (),
    *,
    new_version: bool = True,
) -> ShoppingListReplanned:
    return ShoppingListReplanned(
        plan.buy_plan_id.value,
        shopping_list.shopping_list_id.value,
        plan.pay_now,
        plan.cashback,
        plan.real_total,
        plan.deadline_met,
        plan.is_complete,
        proven_optimal,
        new_version=new_version,
        version=version,
        reasons=reasons,
    )
