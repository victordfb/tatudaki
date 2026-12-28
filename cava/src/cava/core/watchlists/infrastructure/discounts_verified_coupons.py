from datetime import datetime

from cava.core.discounts.application.queries.list_coupons import ListCoupons
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.result import Err, Ok
from cava.core.watchlists.application.ports.coupon_sources import CouponUse
from cava.core.watchlists.domain.coupon_lowering import CouponKey


class DiscountsVerifiedCoupons:
    """Reads the verification events of every stored coupon from the discounts context."""

    def __init__(self, mediator: Mediator) -> None:
        self._mediator = mediator

    def verified_between(self, after: datetime, until: datetime) -> tuple[CouponUse, ...]:
        match self._mediator.send(ListCoupons()):
            case Ok(coupons):
                uses: dict[CouponKey, CouponUse] = {}
                for coupon in coupons:
                    key = CouponKey.of(coupon.source, coupon.code)
                    if any(e.kind == "verified" and after < e.at <= until for e in coupon.history):
                        uses.setdefault(key, CouponUse(key, coupon.source, key.code))
                return tuple(uses[key] for key in sorted(uses))
            case Err(error):
                raise RuntimeError(f"cannot read the coupons: {error.message}")
