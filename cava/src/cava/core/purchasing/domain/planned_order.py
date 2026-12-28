import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from cava.core.purchasing.domain.purchase import Purchase, PurchasedItem
from cava.core.shared_kernel.money import Money


@dataclass(frozen=True, slots=True)
class PlannedOrder:
    """An order of a plan as Purchasing sees it: what to pay now, its shipping, the coupons it uses and its items."""

    order_number: int  # the position in its plan, from 1
    source: str
    seller: str | None
    total: Money
    shipping: Money
    items: tuple[PurchasedItem, ...]
    coupon_codes: tuple[str, ...] = ()  # the discount codes, then the free-shipping code

    def is_same_as(self, purchase: Purchase) -> bool:
        """By value: group, items and planned total (Q51 D22)."""
        return (self.source, self.seller, self.total, self.items) == (
            purchase.source,
            purchase.seller,
            purchase.planned_total,
            purchase.items,
        )


def match_recorded(
    plan_id: uuid.UUID, orders: Sequence[PlannedOrder], purchases: Sequence[Purchase]
) -> dict[int, Purchase]:
    """The purchase that records each order of a plan, by order number.

    A purchase of this plan records its own order. A purchase of an older plan records an order of this one that is
    equal to it by value; each purchase matches at most one order, the oldest purchase first, so a second equal order
    stays recordable (Q51 D22).
    """
    matched: dict[int, Purchase] = {}
    ordered = sorted(purchases, key=lambda purchase: (purchase.recorded_at, purchase.purchase_id))
    carried: list[Purchase] = []
    for purchase in ordered:
        own_order = next((order for order in orders if order.order_number == purchase.order_number), None)
        if purchase.plan_id == plan_id and own_order is not None:
            matched[own_order.order_number] = purchase
        else:
            carried.append(purchase)
    for purchase in carried:
        order = next(
            (order for order in orders if order.order_number not in matched and order.is_same_as(purchase)), None
        )
        if order is not None:
            matched[order.order_number] = purchase
    return matched
