from cava.core.planning.application.ports.recorded_purchases import (
    PurchaseListState,
    PurchaseTracking,
    RecordedOrder,
)
from cava.core.planning.domain.buy_plan import BuyPlanId
from cava.core.planning.domain.shopping_list import ShoppingListId
from cava.core.purchasing.application.ports.purchase_list_repository import PurchaseListRepository
from cava.core.purchasing.application.ports.purchase_repository import PurchaseRepository


class PurchasingRecordedPurchases:
    """Translates between Planning and the Purchasing context, which holds the purchase lists and their purchases."""

    def __init__(self, purchase_lists: PurchaseListRepository, purchases: PurchaseRepository) -> None:
        self._purchase_lists = purchase_lists
        self._purchases = purchases

    def tracking_of(self, shopping_list_id: ShoppingListId) -> PurchaseTracking:
        purchase_list = self._purchase_lists.get(shopping_list_id.value)
        if purchase_list is None:
            return PurchaseTracking()
        state = PurchaseListState.DISMISSED if purchase_list.is_dismissed else PurchaseListState.TO_BUY
        recorded = tuple(
            RecordedOrder(BuyPlanId(purchase.plan_id), purchase.order_number, purchase.coupon_codes)
            for purchase in self._purchases.for_list(shopping_list_id.value)
        )
        return PurchaseTracking(state, purchase_list.is_frozen, recorded)
