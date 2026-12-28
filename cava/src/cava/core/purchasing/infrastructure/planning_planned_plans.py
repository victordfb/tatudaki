import uuid

from cava.core.planning.application.ports.buy_plan_repository import BuyPlanRepository
from cava.core.planning.application.ports.shopping_list_repository import ShoppingListRepository
from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId, SourceOrder
from cava.core.planning.domain.shopping_list import ShoppingListId
from cava.core.purchasing.application.ports.planned_plans import PlannedList, PlannedPlan
from cava.core.purchasing.domain.planned_order import PlannedOrder
from cava.core.purchasing.domain.purchase import PurchasedItem


class PlanningPlannedPlans:
    """Translates between Purchasing and the Planning context, which holds the plans.

    The only Purchasing module that knows Planning. A plan's version is its position among its list's plans (Q51 D3).
    """

    def __init__(self, buy_plans: BuyPlanRepository, shopping_lists: ShoppingListRepository) -> None:
        self._buy_plans = buy_plans
        self._shopping_lists = shopping_lists

    def find(self, plan_id: uuid.UUID) -> PlannedPlan | None:
        buy_plan = self._buy_plans.get(BuyPlanId(plan_id))
        if buy_plan is None:
            return None
        plans = self._buy_plans.list_for(buy_plan.shopping_list_id)
        version = next(index for index, plan in enumerate(plans, start=1) if plan.buy_plan_id == buy_plan.buy_plan_id)
        return _planned_plan_of(buy_plan, version)

    def plans_of(self, shopping_list_id: uuid.UUID) -> tuple[PlannedPlan, ...]:
        plans = self._buy_plans.list_for(ShoppingListId(shopping_list_id))
        return tuple(_planned_plan_of(plan, version) for version, plan in enumerate(plans, start=1))

    def list_info(self, shopping_list_id: uuid.UUID) -> PlannedList | None:
        shopping_list = self._shopping_lists.get(ShoppingListId(shopping_list_id))
        if shopping_list is None:
            return None
        return PlannedList(
            shopping_list_id,
            shopping_list.name,
            shopping_list.mode.value,
            tuple(sorted(product_id.value for product_id in shopping_list.product_ids())),
        )


def _planned_plan_of(buy_plan: BuyPlan, version: int) -> PlannedPlan:
    return PlannedPlan(
        buy_plan.buy_plan_id.value,
        buy_plan.shopping_list_id.value,
        version,
        buy_plan.created_at,
        tuple(_planned_order_of(number, order) for number, order in enumerate(buy_plan.source_orders, start=1)),
        buy_plan.deadline_met,
        buy_plan.is_complete,
    )


def _planned_order_of(order_number: int, order: SourceOrder) -> PlannedOrder:
    codes = [applied.code.value for applied in order.coupons]
    if order.free_shipping_coupon is not None:
        codes.append(order.free_shipping_coupon.value)
    items = [PurchasedItem(item.offer_id.value, item.line_number, item.quantity.units) for item in order.items]
    items.extend(PurchasedItem(extra.offer_id.value, extra.line_number, extra.quantity.units) for extra in order.extras)
    return PlannedOrder(
        order_number,
        order.order_group.source,
        order.order_group.seller,
        order.total,
        order.shipping,
        tuple(items),
        tuple(codes),
    )
