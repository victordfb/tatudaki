from datetime import datetime

from cava.core.purchasing.application.handlers.purchase_views import accuracy_view_of, warnings_of
from cava.core.purchasing.application.ports.offer_limits import OfferLimits
from cava.core.purchasing.application.ports.planned_plans import PlannedPlans
from cava.core.purchasing.application.ports.purchase_list_repository import PurchaseListRepository
from cava.core.purchasing.application.ports.purchase_repository import PurchaseRepository
from cava.core.purchasing.application.queries.get_purchase_status import (
    GetPurchaseStatus,
    OrderStatusView,
    PurchaseListNotMarked,
    PurchaseStatusView,
)
from cava.core.purchasing.domain.limit_warning import LIMIT_WINDOW
from cava.core.purchasing.domain.planned_order import PlannedOrder, match_recorded
from cava.core.purchasing.domain.purchase import Purchase, accuracy_of
from cava.core.purchasing.domain.purchase_list import PurchaseListStatus
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result


class GetPurchaseStatusHandler:
    def __init__(
        self,
        purchase_lists: PurchaseListRepository,
        purchases: PurchaseRepository,
        planned_plans: PlannedPlans,
        offer_limits: OfferLimits,
        clock: Clock,
    ) -> None:
        self._purchase_lists = purchase_lists
        self._purchases = purchases
        self._planned_plans = planned_plans
        self._offer_limits = offer_limits
        self._clock = clock

    def handle(self, request: GetPurchaseStatus) -> Result[PurchaseStatusView, PurchaseListNotMarked]:
        purchase_list = self._purchase_lists.get(request.shopping_list_id)
        if purchase_list is None:
            return Err(PurchaseListNotMarked(request.shopping_list_id))
        info = self._planned_plans.list_info(request.shopping_list_id)
        plans = self._planned_plans.plans_of(request.shopping_list_id)
        latest = plans[-1] if plans else None
        purchases = self._purchases.for_list(request.shopping_list_id)
        now = self._clock.now()
        recent = self._purchases.placed_between(now - LIMIT_WINDOW, now)
        recorded = {} if latest is None else match_recorded(latest.plan_id, latest.orders, purchases)
        orders = () if latest is None else latest.orders
        views = tuple(self._order_view(order, recorded.get(order.order_number), recent, now) for order in orders)
        return Ok(
            PurchaseStatusView(
                shopping_list_id=request.shopping_list_id,
                name="" if info is None else info.name,
                status="dismissed" if purchase_list.status is PurchaseListStatus.DISMISSED else "to_buy",
                frozen=purchase_list.is_frozen,
                plan_id=None if latest is None else latest.plan_id,
                plan_version=None if latest is None else latest.version,
                orders=views,
                accuracy=accuracy_view_of(accuracy_of(purchases)),
                dismissal_reason=purchase_list.dismissal_reason,
            )
        )

    def _order_view(
        self, order: PlannedOrder, purchase: Purchase | None, recent: tuple[Purchase, ...], now: datetime
    ) -> OrderStatusView:
        if purchase is None:
            offer_ids = {item.offer_id for item in order.items}
            return OrderStatusView(
                order.order_number,
                order.source,
                order.seller,
                order.total,
                order.shipping,
                "not_recorded",
                warnings=warnings_of(offer_ids, self._offer_limits, recent, now),
            )
        shipping = purchase.shipping_deviation
        return OrderStatusView(
            order.order_number,
            order.source,
            order.seller,
            order.total,
            order.shipping,
            "recorded",
            purchase_id=purchase.purchase_id.value,
            amount_paid=purchase.amount_paid,
            deviation_amount=purchase.deviation.amount,
            deviation_percent=purchase.deviation.percent,
            shipping_paid=purchase.shipping_paid,
            shipping_deviation_amount=None if shipping is None else shipping.amount,
            shipping_deviation_percent=None if shipping is None else shipping.percent,
            tracking=purchase.tracking,
            placed_at=purchase.placed_at,
            arrived_on=purchase.arrived_on,
            arrival_business_days=purchase.arrival_business_days,
        )
