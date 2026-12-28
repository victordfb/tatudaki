from cava.core.discounts.application.commands.add_coupon import InvalidCoupon
from cava.core.discounts.application.commands.verify_coupon import (
    CouponExpired,
    CouponNotFound,
    CouponVerified,
    VerifyCoupon,
    VerifyCouponError,
)
from cava.core.discounts.application.ports.coupon_repository import CouponRepository
from cava.core.discounts.domain.coupon import CouponId
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result


class VerifyCouponHandler:
    def __init__(self, coupons: CouponRepository, clock: Clock) -> None:
        self._coupons = coupons
        self._clock = clock

    def handle(self, request: VerifyCoupon) -> Result[CouponVerified, VerifyCouponError]:
        if not request.recorded_by.strip():
            return Err(InvalidCoupon("say who verified the coupon"))
        coupon = self._coupons.get(CouponId(request.coupon_id))
        if coupon is None:
            return Err(CouponNotFound(request.coupon_id))
        match coupon.verify(request.recorded_by, self._clock.now()):
            case Err():
                return Err(CouponExpired(request.coupon_id))
            case Ok((verified, event)):
                pass
        self._coupons.save(verified, event)
        assert verified.verified_at is not None
        assert verified.verified_until is not None
        return Ok(CouponVerified(request.coupon_id, verified.verified_at, verified.verified_until))
