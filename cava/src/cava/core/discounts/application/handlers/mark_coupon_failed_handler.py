from cava.core.discounts.application.commands.add_coupon import InvalidCoupon
from cava.core.discounts.application.commands.mark_coupon_failed import MarkCouponFailed, MarkCouponFailedError
from cava.core.discounts.application.commands.verify_coupon import CouponNotFound
from cava.core.discounts.application.ports.coupon_repository import CouponRepository
from cava.core.discounts.domain.coupon import CouponId
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result


class MarkCouponFailedHandler:
    def __init__(self, coupons: CouponRepository, clock: Clock) -> None:
        self._coupons = coupons
        self._clock = clock

    def handle(self, request: MarkCouponFailed) -> Result[None, MarkCouponFailedError]:
        if not request.recorded_by.strip():
            return Err(InvalidCoupon("say who saw the coupon fail"))
        coupon = self._coupons.get(CouponId(request.coupon_id))
        if coupon is None:
            return Err(CouponNotFound(request.coupon_id))
        failed, event = coupon.mark_failed(request.recorded_by, self._clock.now(), request.note)
        self._coupons.save(failed, event)
        return Ok(None)
