from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from cava.core.planning.domain.buy_plan import BuyPlanId
from cava.core.planning.domain.shopping_list import ShoppingListId


class PurchaseListState(StrEnum):
    NOT_MARKED = "not_marked"
    TO_BUY = "to_buy"
    DISMISSED = "dismissed"


@dataclass(frozen=True, slots=True)
class RecordedOrder:
    """An order of a plan that a person recorded as bought, and the coupon codes the purchase used."""

    buy_plan_id: BuyPlanId
    order_number: int  # the position in its plan, from 1
    coupon_codes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PurchaseTracking:
    """What Purchasing knows about a shopping list; the recorded orders are oldest purchase first."""

    state: PurchaseListState = PurchaseListState.NOT_MARKED
    is_frozen: bool = False
    recorded_orders: tuple[RecordedOrder, ...] = ()


class RecordedPurchases(Protocol):
    def tracking_of(self, shopping_list_id: ShoppingListId) -> PurchaseTracking: ...
