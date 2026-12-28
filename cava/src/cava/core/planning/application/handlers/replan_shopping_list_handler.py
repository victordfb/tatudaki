from cava.core.planning.application.commands.replan_shopping_list import (
    ReplanShoppingList,
    ReplanShoppingListError,
    ShoppingListNotReplannable,
    ShoppingListReplanned,
    UnknownShoppingList,
)
from cava.core.planning.application.handlers.shopping_list_planner import ShoppingListPlanner
from cava.core.planning.application.ports.buy_plan_repository import BuyPlanRepository
from cava.core.planning.application.ports.recorded_purchases import PurchaseListState, RecordedPurchases
from cava.core.planning.application.ports.shopping_list_repository import ShoppingListRepository
from cava.core.planning.domain.shopping_list import ShoppingListId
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
    ) -> None:
        self._shopping_lists = shopping_lists
        self._buy_plans = buy_plans
        self._planner = planner
        self._clock = clock
        self._recorded_purchases = recorded_purchases

    def handle(self, request: ReplanShoppingList) -> Result[ShoppingListReplanned, ReplanShoppingListError]:
        shopping_list = self._shopping_lists.get(ShoppingListId(request.shopping_list_id))
        if shopping_list is None:
            return Err(UnknownShoppingList(request.shopping_list_id))
        if self._recorded_purchases is not None:
            tracking = self._recorded_purchases.tracking_of(shopping_list.shopping_list_id)
            if tracking.state is PurchaseListState.DISMISSED:
                return Err(ShoppingListNotReplannable(request.shopping_list_id, "dismissed"))
            if tracking.is_frozen:
                return Err(ShoppingListNotReplannable(request.shopping_list_id, "frozen"))
        # Never stale data: the plan is for a schedule, not for a person who accepted it.
        match self._planner.plan(shopping_list, self._clock.now(), include_stale=False):
            case Err(planning_error):
                return Err(planning_error)
            case Ok(planned):
                pass
        buy_plan = planned.buy_plan
        self._buy_plans.add(buy_plan)
        return Ok(
            ShoppingListReplanned(
                buy_plan.buy_plan_id.value,
                shopping_list.shopping_list_id.value,
                buy_plan.pay_now,
                buy_plan.cashback,
                buy_plan.real_total,
                buy_plan.deadline_met,
                buy_plan.is_complete,
                planned.proven_optimal,
            )
        )
