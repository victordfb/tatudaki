import logging
from dataclasses import dataclass

from cava.core.purchasing.application.commands.errors import InvalidPurchaseRequest, ListDismissed
from cava.core.purchasing.application.commands.record_purchase import (
    CouponOutcomeName,
    CouponUseResult,
    ListNotMarkedToBuy,
    OrderAlreadyRecorded,
    OrderNotFound,
    PlacedInTheFuture,
    PlanNotFound,
    PlanSuperseded,
    PurchaseRecorded,
    RecordPurchase,
    RecordPurchaseError,
)
from cava.core.purchasing.application.handlers.purchase_views import warnings_of
from cava.core.purchasing.application.ports.coupon_use_verifier import CouponUseVerifier
from cava.core.purchasing.application.ports.offer_limits import OfferLimits
from cava.core.purchasing.application.ports.planned_plans import PlannedPlans
from cava.core.purchasing.application.ports.purchase_list_repository import PurchaseListRepository
from cava.core.purchasing.application.ports.purchase_repository import PurchaseRepository
from cava.core.purchasing.domain.coupon_use import CouponUseOutcome
from cava.core.purchasing.domain.limit_warning import LIMIT_WINDOW
from cava.core.purchasing.domain.planned_order import PlannedOrder, match_recorded
from cava.core.purchasing.domain.purchase import Purchase
from cava.core.purchasing.domain.purchase_list import PurchaseList
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result

_logger = logging.getLogger(__name__)


class RecordPurchaseHandler:
    def __init__(
        self,
        purchase_lists: PurchaseListRepository,
        purchases: PurchaseRepository,
        planned_plans: PlannedPlans,
        coupon_use: CouponUseVerifier,
        offer_limits: OfferLimits,
        clock: Clock,
    ) -> None:
        self._purchase_lists = purchase_lists
        self._purchases = purchases
        self._planned_plans = planned_plans
        self._coupon_use = coupon_use
        self._offer_limits = offer_limits
        self._clock = clock

    def handle(self, request: RecordPurchase) -> Result[PurchaseRecorded, RecordPurchaseError]:
        match _checked(request):
            case Err(invalid):
                return Err(invalid)
            case Ok(checked):
                pass
        now = self._clock.now()
        placed_at = request.placed_at or now
        if placed_at.tzinfo is None or placed_at.utcoffset() is None:
            return Err(InvalidPurchaseRequest("the placed time needs a timezone"))
        if placed_at > now:
            return Err(PlacedInTheFuture(placed_at))

        plan = self._planned_plans.find(request.plan_id)
        if plan is None:
            return Err(PlanNotFound(request.plan_id))
        purchase_list = self._purchase_lists.get(plan.shopping_list_id)
        if purchase_list is None:
            return Err(ListNotMarkedToBuy(plan.shopping_list_id))
        if purchase_list.is_dismissed:
            return Err(ListDismissed(plan.shopping_list_id))
        latest = self._planned_plans.plans_of(plan.shopping_list_id)[-1]
        if latest.plan_id != plan.plan_id:
            return Err(PlanSuperseded(plan.plan_id, latest.plan_id))
        order = plan.order(request.order_number)
        if order is None:
            return Err(OrderNotFound(plan.plan_id, request.order_number))

        stored = self._purchases.for_list(plan.shopping_list_id)
        existing = match_recorded(plan.plan_id, plan.orders, stored).get(order.order_number)
        coupon_codes = order.coupon_codes if checked.coupon_codes is None else checked.coupon_codes
        if existing is not None:
            if not _is_replay(existing, request, checked.tracking, checked.coupon_codes):
                return Err(OrderAlreadyRecorded(existing.purchase_id.value))
            return Ok(self._result(existing, purchase_list, order, replayed=True))

        purchase = Purchase.record(
            shopping_list_id=plan.shopping_list_id,
            plan_id=plan.plan_id,
            order_number=order.order_number,
            source=order.source,
            seller=order.seller,
            planned_total=order.total,
            planned_shipping=order.shipping,
            amount_paid=request.amount_paid,
            placed_at=placed_at,
            recorded_at=now,
            recorded_by=request.recorded_by,
            items=order.items,
            coupon_codes=coupon_codes,
            tracking=checked.tracking,
            shipping_paid=request.shipping_paid,
        )
        frozen_list = purchase_list.freeze(now)
        self._purchases.add_with_freeze(purchase, frozen_list)
        return Ok(self._result(purchase, frozen_list, order, replayed=False))

    def _result(
        self, purchase: Purchase, purchase_list: PurchaseList, order: PlannedOrder, *, replayed: bool
    ) -> PurchaseRecorded:
        # The purchase is saved before its coupons are verified, and verifying them never fails the record (Q51 D16).
        results = tuple(self._verified(purchase, code) for code in purchase.coupon_codes)
        others = tuple(
            other
            for other in self._purchases.placed_between(purchase.placed_at - LIMIT_WINDOW, purchase.placed_at)
            if other.purchase_id != purchase.purchase_id
        )
        warnings = warnings_of(
            {item.offer_id for item in purchase.items}, self._offer_limits, others, purchase.placed_at
        )
        shipping = purchase.shipping_deviation
        assert purchase_list.frozen_at is not None
        return PurchaseRecorded(
            purchase_id=purchase.purchase_id.value,
            shopping_list_id=purchase.shopping_list_id,
            plan_id=purchase.plan_id,
            order_number=order.order_number,
            planned_total=purchase.planned_total,
            amount_paid=purchase.amount_paid,
            deviation_amount=purchase.deviation.amount,
            deviation_percent=purchase.deviation.percent,
            planned_shipping=purchase.planned_shipping,
            shipping_paid=purchase.shipping_paid,
            shipping_deviation_amount=None if shipping is None else shipping.amount,
            shipping_deviation_percent=None if shipping is None else shipping.percent,
            tracking=purchase.tracking,
            placed_at=purchase.placed_at,
            recorded_at=purchase.recorded_at,
            recorded_by=purchase.recorded_by,
            frozen_at=purchase_list.frozen_at,
            coupon_codes=purchase.coupon_codes,
            coupon_results=results,
            warnings=warnings,
            replayed=replayed,
        )

    def _verified(self, purchase: Purchase, code: str) -> CouponUseResult:
        try:
            outcome = self._coupon_use.verify(
                purchase.source,
                purchase.seller,
                code,
                purchase.placed_at,
                purchase.recorded_by,
                f"purchase {purchase.purchase_id.value}",
            )
        except Exception:
            _logger.exception("Verifying coupon %s of the purchase %s failed", code, purchase.purchase_id.value)
            outcome = CouponUseOutcome.FAILED
        return CouponUseResult(code, _OUTCOME_NAMES[outcome])


_OUTCOME_NAMES: dict[CouponUseOutcome, CouponOutcomeName] = {
    CouponUseOutcome.VERIFIED: "verified",
    CouponUseOutcome.ALREADY_VERIFIED_LATER: "already_verified_later",
    CouponUseOutcome.SUPERSEDED: "superseded",
    CouponUseOutcome.EXPIRED_BEFORE_USE: "expired_before_use",
    CouponUseOutcome.UNKNOWN_COUPON: "unknown_coupon",
    CouponUseOutcome.FAILED: "failed",
}


@dataclass(frozen=True, slots=True)
class _Checked:
    tracking: str | None
    coupon_codes: tuple[str, ...] | None  # normalized; None: the request did not say


def _checked(request: RecordPurchase) -> Result[_Checked, InvalidPurchaseRequest]:
    if not request.recorded_by.strip():
        return Err(InvalidPurchaseRequest("say who recorded the purchase"))
    if not request.amount_paid.is_positive():
        return Err(InvalidPurchaseRequest(f"the amount paid must be above zero, got {request.amount_paid}"))
    shipping = request.shipping_paid
    if shipping is not None and (shipping.is_negative() or shipping > request.amount_paid):
        return Err(InvalidPurchaseRequest(f"the shipping paid {shipping} must be between zero and the amount paid"))
    if request.order_number < 1:
        return Err(InvalidPurchaseRequest(f"an order number starts at 1, got {request.order_number}"))
    tracking = None if request.tracking is None or not request.tracking.strip() else request.tracking.strip()
    if request.coupon_codes is None:
        return Ok(_Checked(tracking, None))
    codes = tuple(code.strip().upper() for code in request.coupon_codes)
    if any(not code or any(character.isspace() for character in code) for code in codes):
        return Err(InvalidPurchaseRequest("a coupon code cannot be blank or contain whitespace"))
    if len(set(codes)) != len(codes):
        return Err(InvalidPurchaseRequest("a coupon code is listed twice"))
    return Ok(_Checked(tracking, codes))


def _is_replay(
    stored: Purchase, request: RecordPurchase, tracking: str | None, coupon_codes: tuple[str, ...] | None
) -> bool:
    """The same data again for the same plan and order (Q51 D15); what the request leaves out is not compared."""
    same_place = stored.plan_id == request.plan_id and stored.order_number == request.order_number
    return (
        same_place
        and stored.amount_paid == request.amount_paid
        and stored.shipping_paid == request.shipping_paid
        and stored.tracking == tracking
        and (request.placed_at is None or stored.placed_at == request.placed_at)
        and (coupon_codes is None or stored.coupon_codes == coupon_codes)
    )
