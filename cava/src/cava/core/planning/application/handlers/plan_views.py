from typing import Literal

from cava.core.planning.application.ports.shopping_list_repository import ShoppingListRepository
from cava.core.planning.application.queries.get_plan import (
    AppliedCouponView,
    BuyPlanView,
    CheapestPerItemView,
    EarnedCashbackView,
    ExtraItemView,
    LateItemView,
    OptimisticOrderView,
    PlannedItemView,
    SingleStoreView,
    SourceOrderView,
    UnfulfillableLineView,
)
from cava.core.planning.application.queries.list_plans import BuyPlanSummary
from cava.core.planning.domain.buy_plan import AppliedCoupon, BuyPlan, ExtraItem, LateItem, PlannedItem, SourceOrder
from cava.core.planning.domain.cashback import EarnedCashback
from cava.core.planning.domain.coupon import CouponCode
from cava.core.planning.domain.plan_problem import UnfulfillableLine
from cava.core.planning.domain.plan_versions import PlanHistory
from cava.core.planning.domain.shopping_list import ShoppingList


def to_buy_plan_view(plan: BuyPlan, shopping_list_name: str, history: PlanHistory | None = None) -> BuyPlanView:
    version, status = _version_and_status(plan, history)
    return BuyPlanView(
        buy_plan_id=plan.buy_plan_id.value,
        shopping_list_id=plan.shopping_list_id.value,
        shopping_list_name=shopping_list_name,
        created_at=plan.created_at,
        source_orders=tuple(_to_source_order_view(order) for order in plan.source_orders),
        pay_now=plan.pay_now,
        optimistic_pay_now=plan.optimistic_pay_now,
        cashback=plan.cashback,
        real_total=plan.real_total,
        optimistic_cashback=plan.optimistic_cashback,
        optimistic_real_total=plan.optimistic_real_total,
        data_as_of=plan.data_as_of,
        uses_stale_data=plan.uses_stale_data,
        deadline=plan.deadline,
        deadline_met=plan.deadline_met,
        late_items=tuple(_to_late_item_view(late) for late in plan.late_items),
        is_complete=plan.is_complete,
        unfulfillable_lines=tuple(_to_unfulfillable_line_view(line) for line in plan.unfulfillable_lines),
        proven_optimal=plan.proven_optimal,
        single_store=_to_single_store_view(plan),
        cheapest_per_item=_to_cheapest_per_item_view(plan),
        listings_awaiting_review=plan.listings_awaiting_review,
        awaiting_review_notice=_awaiting_review_notice(plan.listings_awaiting_review),
        version=version,
        status=status,
        version_reasons=plan.version_reasons,
        refresh_failed_sources=plan.refresh_failed_sources,
        refresh_notice=_refresh_notice(plan.refresh_failed_sources),
    )


def to_buy_plan_summary(plan: BuyPlan, shopping_list_name: str, history: PlanHistory | None = None) -> BuyPlanSummary:
    version, status = _version_and_status(plan, history)
    return BuyPlanSummary(
        buy_plan_id=plan.buy_plan_id.value,
        shopping_list_id=plan.shopping_list_id.value,
        shopping_list_name=shopping_list_name,
        created_at=plan.created_at,
        source_order_count=len(plan.source_orders),
        pay_now=plan.pay_now,
        cashback=plan.cashback,
        real_total=plan.real_total,
        data_as_of=plan.data_as_of,
        uses_stale_data=plan.uses_stale_data,
        deadline=plan.deadline,
        deadline_met=plan.deadline_met,
        is_complete=plan.is_complete,
        proven_optimal=plan.proven_optimal,
        version=version,
        status=status,
        version_reasons=plan.version_reasons,
    )


def _version_and_status(plan: BuyPlan, history: PlanHistory | None) -> tuple[int, Literal["current", "superseded"]]:
    """A plan seen alone is the only one of its list."""
    if history is None:
        return 1, "current"
    return history.version_of(plan.buy_plan_id), "current" if history.is_current(plan.buy_plan_id) else "superseded"


def _refresh_notice(failed_sources: tuple[str, ...] | None) -> str | None:
    if not failed_sources:
        return None
    return f"Não foi possível atualizar {', '.join(failed_sources)}; usadas ofertas com menos de 24 h"


def shopping_list_of(plan: BuyPlan, shopping_lists: ShoppingListRepository) -> ShoppingList:
    """A plan is saved only after its list, so a missing list is a data-integrity bug, not a business outcome."""
    shopping_list = shopping_lists.get(plan.shopping_list_id)
    if shopping_list is None:
        raise LookupError(
            f"buy plan {plan.buy_plan_id.value} references the missing shopping list {plan.shopping_list_id.value}"
        )
    return shopping_list


def _awaiting_review_notice(listings: int | None) -> str | None:
    if not listings:
        return None
    return "1 anúncio aguardando revisão" if listings == 1 else f"{listings} anúncios aguardando revisão"


def _to_source_order_view(order: SourceOrder) -> SourceOrderView:
    return SourceOrderView(
        source=order.order_group.source,
        seller=order.order_group.seller,
        display_name=order.order_group.display_name,
        payment_method=order.payment_method.value,
        items=tuple(_to_planned_item_view(item) for item in order.items),
        extras=tuple(_to_extra_item_view(extra) for extra in order.extras),
        subtotal=order.subtotal,
        shipping=order.shipping,
        coupons=_to_applied_coupon_views(order.coupons),
        free_shipping_coupon=_code_value(order.free_shipping_coupon),
        discount=order.discount,
        total=order.total,
        earned_cashback=_to_earned_cashback_views(order.earned_cashback),
        cashback=order.cashback,
        real_total=order.real_total,
        optimistic=OptimisticOrderView(
            shipping=order.optimistic.shipping,
            coupons=_to_applied_coupon_views(order.optimistic.coupons),
            free_shipping_coupon=_code_value(order.optimistic.free_shipping_coupon),
            discount=order.optimistic.discount,
            total=order.optimistic_total,
            earned_cashback=_to_earned_cashback_views(order.optimistic.earned_cashback),
            cashback=order.optimistic.cashback,
            real_total=order.optimistic_real_total,
        ),
        shipping_basis=None if order.shipping_basis is None else order.shipping_basis.value,
    )


def _to_applied_coupon_views(coupons: tuple[AppliedCoupon, ...]) -> tuple[AppliedCouponView, ...]:
    return tuple(AppliedCouponView(coupon.code.value, coupon.discount) for coupon in coupons)


def _to_earned_cashback_views(earned: tuple[EarnedCashback, ...]) -> tuple[EarnedCashbackView, ...]:
    return tuple(EarnedCashbackView(provider=e.provider, kind=e.kind.value, amount=e.amount) for e in earned)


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
        expected_arrival=item.expected_arrival,
        arrival_is_estimated=item.arrival_is_estimated,
    )


def _to_extra_item_view(extra: ExtraItem) -> ExtraItemView:
    return ExtraItemView(
        line_number=extra.line_number,
        label=extra.label,
        product_id=extra.product_id.value,
        offer_id=extra.offer_id.value,
        payment_method=extra.payment_method.value,
        quantity=extra.quantity.units,
        unit_price=extra.unit_price,
        subtotal=extra.subtotal,
        expected_arrival=extra.expected_arrival,
        arrival_is_estimated=extra.arrival_is_estimated,
    )


def _to_late_item_view(late: LateItem) -> LateItemView:
    return LateItemView(
        line_number=late.line_number,
        label=late.label,
        offer_id=late.offer_id.value,
        quantity=late.quantity.units,
        expected_arrival=late.expected_arrival,
        days_late=late.days_late,
        refs=late.refs,
        arrival_is_estimated=late.arrival_is_estimated,
    )


def _to_unfulfillable_line_view(line: UnfulfillableLine) -> UnfulfillableLineView:
    return UnfulfillableLineView(
        line_number=line.line_number,
        label=line.label,
        quantity=line.quantity.units,
        reason=line.reason.value,
        available_units=line.available_units,
        description=line.description,
        refs=line.refs,
    )


def _to_single_store_view(plan: BuyPlan) -> SingleStoreView | None:
    if plan.single_store is None or plan.single_store_saving is None:
        return None
    order_group = plan.single_store.order_group
    return SingleStoreView(
        source=order_group.source,
        seller=order_group.seller,
        display_name=order_group.display_name,
        total=plan.single_store.total,
        saving=plan.single_store_saving.amount,
        saving_percent=plan.single_store_saving.percent,
    )


def _to_cheapest_per_item_view(plan: BuyPlan) -> CheapestPerItemView | None:
    if plan.cheapest_per_item_total is None or plan.cheapest_per_item_saving is None:
        return None
    return CheapestPerItemView(
        total=plan.cheapest_per_item_total,
        saving=plan.cheapest_per_item_saving.amount,
        saving_percent=plan.cheapest_per_item_saving.percent,
    )
