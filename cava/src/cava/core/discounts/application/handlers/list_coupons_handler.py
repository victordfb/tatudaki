from datetime import datetime
from typing import Literal, Never

from cava.core.discounts.application.ports.coupon_repository import CouponRepository
from cava.core.discounts.application.queries.list_coupons import CouponEventView, CouponView, ListCoupons
from cava.core.discounts.domain.coupon import (
    AmountDiscount,
    Coupon,
    CouponVerificationState,
    FreeShippingDiscount,
    PercentDiscount,
)
from cava.core.discounts.domain.coupon_event import CouponEvent
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Ok, Result


class ListCouponsHandler:
    def __init__(self, coupons: CouponRepository, clock: Clock) -> None:
        self._coupons = coupons
        self._clock = clock

    def handle(self, request: ListCoupons) -> Result[tuple[CouponView, ...], Never]:
        now = self._clock.now()
        coupons = [
            coupon
            for coupon in self._coupons.list_all()
            if (request.source is None or coupon.source == request.source)
            and not (request.usable_only and _is_unusable(coupon, now))
        ]
        coupons.sort(key=_order_of)
        events = self._coupons.events_of(coupon.coupon_id for coupon in coupons)
        return Ok(tuple(_view_of(coupon, events.get(coupon.coupon_id, ()), now) for coupon in coupons))


def _is_unusable(coupon: Coupon, now: datetime) -> bool:
    return coupon.is_expired_at(now) or coupon.verification is CouponVerificationState.FAILED


def _order_of(coupon: Coupon) -> tuple[str, bool, str, str, datetime]:
    return (coupon.source, coupon.seller is not None, coupon.seller or "", coupon.code.value, coupon.added_at)


def _view_of(coupon: Coupon, history: tuple[CouponEvent, ...], now: datetime) -> CouponView:
    kind: Literal["percent", "amount", "free_shipping"]
    percent = cap = amount = None
    match coupon.discount:
        case PercentDiscount(percent=percent_value, cap=cap_value):
            kind = "percent"
            percent = percent_value
            cap = None if cap_value is None else cap_value.amount
        case AmountDiscount(amount=amount_value):
            kind = "amount"
            amount = amount_value.amount
        case FreeShippingDiscount():
            kind = "free_shipping"
    minimum = coupon.minimum
    return CouponView(
        coupon_id=coupon.coupon_id.value,
        source=coupon.source,
        seller=coupon.seller,
        code=coupon.code.value,
        provenance=coupon.provenance.value,
        discount_kind=kind,
        percent=percent,
        cap=cap,
        amount=amount,
        minimum_amount=None if minimum is None else minimum.amount.amount,
        minimum_base=None if minimum is None else minimum.base.value,
        eligible_product_ids=coupon.eligible_product_ids,
        eligibility_known=coupon.eligibility_known,
        stackable=coupon.stackable,
        multi_use=coupon.multi_use,
        expires_at=coupon.expires_at,
        is_expired=coupon.is_expired_at(now),
        cashback_provider=coupon.cashback_provider,
        verification=coupon.verification_at(now).value,
        verified_at=coupon.verified_at,
        verified_until=coupon.verified_until,
        added_at=coupon.added_at,
        origin=coupon.origin,
        first_seen_at=coupon.first_seen_at,
        last_seen_at=coupon.last_seen_at,
        history=tuple(CouponEventView(event.kind.value, event.at, event.by, event.note) for event in history),
    )
