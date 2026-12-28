from datetime import datetime

from cava.core.discounts.application.commands.verify_coupon_used import (
    CouponExpiredBeforeUse,
    CouponUseRecorded,
    UnknownCoupon,
    VerifyCouponUsed,
    VerifyCouponUsedError,
)
from cava.core.purchasing.domain.coupon_use import CouponUseOutcome
from cava.core.shared_kernel.messaging import RequestHandler
from cava.core.shared_kernel.result import Err, Ok


class DiscountsCouponUseVerifier:
    """Translates between Purchasing and the Discounts context, which holds the coupons and their rules."""

    def __init__(
        self, verify_coupon_used: RequestHandler[VerifyCouponUsed, CouponUseRecorded, VerifyCouponUsedError]
    ) -> None:
        self._verify_coupon_used = verify_coupon_used

    def verify(
        self, source: str, seller: str | None, code: str, used_at: datetime, by: str, note: str
    ) -> CouponUseOutcome:
        match self._verify_coupon_used.handle(VerifyCouponUsed(source, seller, code, used_at, by, note)):
            case Ok(recorded):
                return CouponUseOutcome(recorded.outcome)
            case Err(UnknownCoupon()):
                return CouponUseOutcome.UNKNOWN_COUPON
            case Err(CouponExpiredBeforeUse()):
                return CouponUseOutcome.EXPIRED_BEFORE_USE
            case Err(invalid):
                raise ValueError(invalid.message)
