from typing import Literal, Never

from cava.core.purchasing.application.ports.planned_plans import PlannedPlans
from cava.core.purchasing.application.ports.purchase_list_repository import PurchaseListRepository
from cava.core.purchasing.application.ports.purchase_repository import PurchaseRepository
from cava.core.purchasing.application.queries.list_purchase_lists import ListPurchaseLists, PurchaseListView
from cava.core.purchasing.domain.planned_order import match_recorded
from cava.core.purchasing.domain.purchase import accuracy_of
from cava.core.purchasing.domain.purchase_list import PurchaseList, PurchaseListStatus
from cava.core.shared_kernel.result import Ok, Result


class ListPurchaseListsHandler:
    def __init__(
        self, purchase_lists: PurchaseListRepository, purchases: PurchaseRepository, planned_plans: PlannedPlans
    ) -> None:
        self._purchase_lists = purchase_lists
        self._purchases = purchases
        self._planned_plans = planned_plans

    def handle(self, request: ListPurchaseLists) -> Result[tuple[PurchaseListView, ...], Never]:
        lists = [
            purchase_list
            for purchase_list in self._purchase_lists.list_all()
            if request.include_dismissed or not purchase_list.is_dismissed
        ]
        return Ok(tuple(self._view_of(purchase_list) for purchase_list in lists))

    def _view_of(self, purchase_list: PurchaseList) -> PurchaseListView:
        shopping_list_id = purchase_list.shopping_list_id
        info = self._planned_plans.list_info(shopping_list_id)
        plans = self._planned_plans.plans_of(shopping_list_id)
        latest = plans[-1] if plans else None
        purchases = self._purchases.for_list(shopping_list_id)
        accuracy = accuracy_of(purchases)
        recorded = 0 if latest is None else len(match_recorded(latest.plan_id, latest.orders, purchases))
        status: Literal["to_buy", "dismissed"] = (
            "dismissed" if purchase_list.status is PurchaseListStatus.DISMISSED else "to_buy"
        )
        return PurchaseListView(
            shopping_list_id=shopping_list_id,
            name="" if info is None else info.name,
            status=status,
            origin=purchase_list.origin.value,
            marked_at=purchase_list.marked_at,
            frozen=purchase_list.is_frozen,
            automatically_replannable=purchase_list.automatically_replannable,
            plan_version=None if latest is None else latest.version,
            recorded_orders=recorded,
            total_orders=0 if latest is None else len(latest.orders),
            planned_total=accuracy.planned,
            amount_paid=accuracy.paid,
            deviation_amount=accuracy.deviation.amount,
            deviation_percent=accuracy.deviation.percent,
            product_ids=() if info is None else info.product_ids,
            dismissal_reason=purchase_list.dismissal_reason,
        )
