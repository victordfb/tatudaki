from cava.core.planning.application.commands.create_buy_plan import PlanningFailed
from cava.core.planning.application.commands.replan_remaining import (
    NothingRecorded,
    NothingRemaining,
    NotToBuy,
    RemainingReplanned,
    ReplanListNotFound,
    ReplanRemaining,
    ReplanRemainingError,
)
from cava.core.planning.application.handlers.plan_reporting import report_current_plan
from cava.core.planning.application.handlers.shopping_list_planner import ShoppingListPlanner, UsageKey
from cava.core.planning.application.ports.buy_plan_repository import BuyPlanRepository
from cava.core.planning.application.ports.plan_alerts import PlanAlerts
from cava.core.planning.application.ports.recorded_purchases import PurchaseListState, RecordedPurchases
from cava.core.planning.application.ports.shopping_list_repository import ShoppingListRepository
from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId, SourceOrder
from cava.core.planning.domain.coupon import CouponCode
from cava.core.planning.domain.remaining_demand import assembled_plan, remaining_list
from cava.core.planning.domain.shopping_list import ShoppingListId
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result


class ReplanRemainingHandler:
    def __init__(
        self,
        shopping_lists: ShoppingListRepository,
        buy_plans: BuyPlanRepository,
        recorded_purchases: RecordedPurchases,
        planner: ShoppingListPlanner,
        clock: Clock,
        plan_alerts: PlanAlerts | None = None,
    ) -> None:
        self._plan_alerts = plan_alerts
        self._shopping_lists = shopping_lists
        self._buy_plans = buy_plans
        self._recorded_purchases = recorded_purchases
        self._planner = planner
        self._clock = clock

    def handle(self, request: ReplanRemaining) -> Result[RemainingReplanned, ReplanRemainingError]:
        shopping_list_id = ShoppingListId(request.shopping_list_id)
        shopping_list = self._shopping_lists.get(shopping_list_id)
        if shopping_list is None:
            return Err(ReplanListNotFound(request.shopping_list_id))
        tracking = self._recorded_purchases.tracking_of(shopping_list_id)
        if tracking.state is not PurchaseListState.TO_BUY:
            return Err(NotToBuy(request.shopping_list_id, dismissed=tracking.state is PurchaseListState.DISMISSED))
        if not tracking.recorded_orders:
            return Err(NothingRecorded(request.shopping_list_id))

        plans = {plan.buy_plan_id: plan for plan in self._buy_plans.list_for(shopping_list_id)}
        fixed_orders: list[SourceOrder] = []
        fixed_plans: dict[BuyPlanId, BuyPlan] = {}
        used_coupons: set[UsageKey] = set()
        for recorded in tracking.recorded_orders:
            plan = plans.get(recorded.buy_plan_id)
            if plan is None or not 1 <= recorded.order_number <= len(plan.source_orders):
                raise LookupError(
                    f"the recorded order {recorded.order_number} of plan {recorded.buy_plan_id.value} does not exist"
                )
            order = plan.source_orders[recorded.order_number - 1]
            fixed_orders.append(order)
            fixed_plans[plan.buy_plan_id] = plan
            used_coupons.update((order.order_group.source, CouponCode(code)) for code in recorded.coupon_codes)

        remaining = remaining_list(shopping_list, fixed_orders)
        if remaining is None:
            return Err(NothingRemaining(request.shopping_list_id))
        now = self._clock.now()
        match self._planner.plan(
            remaining.shopping_list,
            now,
            include_stale=request.include_stale,
            used_coupons=used_coupons,
            refresh=True,
        ):
            case Err(planning_error):
                return Err(planning_error)
            case Ok(planned):
                pass
        match assembled_plan(
            BuyPlanId.new(), shopping_list, remaining, fixed_orders, tuple(fixed_plans.values()), planned.buy_plan
        ):
            case Err(partly_recorded):
                return Err(PlanningFailed(partly_recorded.reason))
            case Ok(buy_plan):
                pass
        self._buy_plans.add(buy_plan)
        report_current_plan(self._plan_alerts, shopping_list, buy_plan, len(plans) + 1, "checked")
        return Ok(
            RemainingReplanned(
                buy_plan.buy_plan_id.value,
                request.shopping_list_id,
                len(fixed_orders),
                len(planned.buy_plan.source_orders),
                buy_plan.pay_now,
                buy_plan.cashback,
                buy_plan.real_total,
                buy_plan.deadline_met,
                buy_plan.is_complete,
                planned.proven_optimal,
            )
        )
