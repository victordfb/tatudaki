from typing import Literal

from cava.core.discounts.application.commands.add_coupon import InvalidCoupon
from cava.core.discounts.application.commands.verify_coupon_used import (
    CouponExpiredBeforeUse,
    CouponUseRecorded,
    UnknownCoupon,
    VerifyCouponUsed,
    VerifyCouponUsedError,
)
from cava.core.discounts.application.ports.coupon_repository import CouponRepository
from cava.core.discounts.domain.coupon import CouponCode, CouponUseOutcome
from cava.core.discounts.domain.coupon_event import CouponEventKind
from cava.core.shared_kernel.result import Err, Ok, Result


class VerifyCouponUsedHandler:
    def __init__(self, coupons: CouponRepository) -> None:
        self._coupons = coupons

    def handle(self, request: VerifyCouponUsed) -> Result[CouponUseRecorded, VerifyCouponUsedError]:
        if not request.recorded_by.strip():
            return Err(InvalidCoupon("say who verified the coupon"))
        if request.used_at.tzinfo is None or request.used_at.utcoffset() is None:
            return Err(InvalidCoupon("the use of a coupon needs a timezone-aware instant"))
        try:
            code = CouponCode(request.code)
        except ValueError as invalid_code:
            return Err(InvalidCoupon(str(invalid_code)))
        source = request.source.strip()
        seller = None if request.seller is None else request.seller.strip()
        coupon = self._coupons.find_current(source, seller, code, request.used_at)
        if coupon is None:
            exists = any(
                (stored.source, stored.seller, stored.code) == (source, seller, code)
                for stored in self._coupons.list_all()
            )
            if exists:
                return Err(CouponExpiredBeforeUse(source, seller, code.value))
            return Err(UnknownCoupon(source, seller, code.value))
        events = self._coupons.events_of([coupon.coupon_id])[coupon.coupon_id]
        last_failure_at = max((event.at for event in events if event.kind is CouponEventKind.FAILED), default=None)
        match coupon.verify_by_use(request.recorded_by, request.used_at, last_failure_at, request.note):
            case Err():
                return Err(CouponExpiredBeforeUse(source, seller, code.value))
            case Ok(used):
                pass
        if used.outcome is CouponUseOutcome.VERIFIED:
            assert used.event is not None
            self._coupons.save(used.coupon, used.event)
        verified = used.coupon
        return Ok(CouponUseRecorded(_OUTCOMES[used.outcome], verified.verified_at, verified.verified_until))


_OUTCOMES: dict[CouponUseOutcome, Literal["verified", "already_verified_later", "superseded"]] = {
    CouponUseOutcome.VERIFIED: "verified",
    CouponUseOutcome.ALREADY_VERIFIED_LATER: "already_verified_later",
    CouponUseOutcome.SUPERSEDED: "superseded",
}
