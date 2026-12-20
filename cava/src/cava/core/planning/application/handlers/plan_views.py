from cava.core.planning.application.ports.shopping_list_repository import ShoppingListRepository
from cava.core.planning.application.queries.get_plan import (
    AppliedCouponView,
    BuyPlanView,
    OptimisticOrderView,
    PlannedItemView,
    SourceOrderView,
)
from cava.core.planning.application.queries.list_plans import BuyPlanSummary
from cava.core.planning.domain.buy_plan import AppliedCoupon, BuyPlan, PlannedItem, SourceOrder
from cava.core.planning.domain.coupon import CouponCode
from cava.core.planning.domain.shopping_list import ShoppingList


def to_buy_plan_view(plan: BuyPlan, shopping_list_name: str) -> BuyPlanView:
    return BuyPlanView(
        buy_plan_id=plan.buy_plan_id.value,
        shopping_list_id=plan.shopping_list_id.value,
        shopping_list_name=shopping_list_name,
        created_at=plan.created_at,
        source_orders=tuple(_to_source_order_view(order) for order in plan.source_orders),
        pay_now=plan.pay_now,
        optimistic_pay_now=plan.optimistic_pay_now,
    )


def to_buy_plan_summary(plan: BuyPlan, shopping_list_name: str) -> BuyPlanSummary:
    return BuyPlanSummary(
        buy_plan_id=plan.buy_plan_id.value,
        shopping_list_id=plan.shopping_list_id.value,
        shopping_list_name=shopping_list_name,
        created_at=plan.created_at,
        source_order_count=len(plan.source_orders),
        pay_now=plan.pay_now,
    )


def shopping_list_of(plan: BuyPlan, shopping_lists: ShoppingListRepository) -> ShoppingList:
    """A plan is saved only after its list, so a missing list is a data-integrity bug, not a business outcome."""
    shopping_list = shopping_lists.get(plan.shopping_list_id)
    if shopping_list is None:
        raise LookupError(
            f"buy plan {plan.buy_plan_id.value} references the missing shopping list {plan.shopping_list_id.value}"
        )
    return shopping_list


def _to_source_order_view(order: SourceOrder) -> SourceOrderView:
    return SourceOrderView(
        source=order.order_group.source,
        seller=order.order_group.seller,
        display_name=order.order_group.display_name,
        payment_method=order.payment_method.value,
        items=tuple(_to_planned_item_view(item) for item in order.items),
        subtotal=order.subtotal,
        shipping=order.shipping,
        coupons=_to_applied_coupon_views(order.coupons),
        free_shipping_coupon=_code_value(order.free_shipping_coupon),
        discount=order.discount,
        total=order.total,
        optimistic=OptimisticOrderView(
            shipping=order.optimistic.shipping,
            coupons=_to_applied_coupon_views(order.optimistic.coupons),
            free_shipping_coupon=_code_value(order.optimistic.free_shipping_coupon),
            discount=order.optimistic.discount,
            total=order.optimistic_total,
        ),
    )


def _to_applied_coupon_views(coupons: tuple[AppliedCoupon, ...]) -> tuple[AppliedCouponView, ...]:
    return tuple(AppliedCouponView(coupon.code.value, coupon.discount) for coupon in coupons)


def _code_value(code: CouponCode | None) -> str | None:
    return None if code is None else code.value


def _to_planned_item_view(item: PlannedItem) -> PlannedItemView:
    return PlannedItemView(
        line_number=item.line_number,
        line_label=item.line_label,
        product_id=item.product_id.value,
        offer_id=item.offer_id.value,
        payment_method=item.payment_method.value,
        quantity=item.quantity.units,
        unit_price=item.unit_price,
        subtotal=item.subtotal,
        refs=item.refs,
    )
