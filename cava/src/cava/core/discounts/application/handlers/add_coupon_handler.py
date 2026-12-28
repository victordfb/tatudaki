from datetime import datetime, time
from decimal import Decimal
from uuid import UUID

from cava.core.discounts.application.commands.add_coupon import (
    AddCoupon,
    AddCouponError,
    CouponAlreadyExists,
    InvalidCoupon,
)
from cava.core.discounts.application.ports.coupon_repository import CouponRepository
from cava.core.discounts.domain.coupon import (
    AmountDiscount,
    Coupon,
    CouponCode,
    CouponDiscount,
    CouponMinimum,
    FreeShippingDiscount,
    MinimumBase,
    PercentDiscount,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, Clock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result


class AddCouponHandler:
    def __init__(self, coupons: CouponRepository, clock: Clock) -> None:
        self._coupons = coupons
        self._clock = clock

    def handle(self, request: AddCoupon) -> Result[UUID, AddCouponError]:
        now = self._clock.now()
        try:
            coupon, event = Coupon.add(
                source=request.source,
                code=CouponCode(request.code),
                discount=_discount_of(request),
                now=now,
                by=request.recorded_by,
                seller=request.seller,
                minimum=_minimum_of(request),
                eligible_product_ids=request.eligible_product_ids,
                eligibility_known=request.eligibility_known,
                stackable=request.stackable,
                multi_use=request.multi_use,
                expires_at=_end_of_day(request),
                cashback_provider=request.cashback_provider,
            )
        except (ValueError, TypeError, ArithmeticError) as invalid:
            return Err(InvalidCoupon(str(invalid)))
        current = self._coupons.find_current(coupon.source, coupon.seller, coupon.code, now)
        if current is not None:
            return Err(CouponAlreadyExists(current.coupon_id.value))
        self._coupons.add(coupon, event)
        return Ok(coupon.coupon_id.value)


def _discount_of(request: AddCoupon) -> CouponDiscount:
    kind = request.discount_kind
    if kind is None:
        if (request.percent is None) == (request.amount is None):
            raise ValueError("give the discount kind, or exactly one of percent and amount")
        kind = "percent" if request.percent is not None else "amount"
    match kind:
        case "percent":
            if request.percent is None or request.amount is not None:
                raise ValueError("a percent coupon needs a percent and no amount")
            return PercentDiscount(_decimal(request.percent), None if request.cap is None else _money(request.cap))
        case "amount":
            if request.amount is None or request.percent is not None or request.cap is not None:
                raise ValueError("a fixed coupon needs an amount, and no percent or cap")
            return AmountDiscount(_money(request.amount))
        case "free_shipping":
            if request.percent is not None or request.cap is not None or request.amount is not None:
                raise ValueError("a free-shipping coupon takes no percent, cap or amount")
            return FreeShippingDiscount()


def _minimum_of(request: AddCoupon) -> CouponMinimum | None:
    if request.minimum_amount is None and request.minimum_base is None:
        return None
    if request.minimum_amount is None or request.minimum_base is None:
        raise ValueError("a minimum needs both its amount and its base (eligible items or whole order)")
    return CouponMinimum(_money(request.minimum_amount), MinimumBase(request.minimum_base))


def _end_of_day(request: AddCoupon) -> datetime | None:
    if request.expires_on is None:
        return None
    return datetime.combine(request.expires_on, time.max, BUSINESS_TIME_ZONE)


def _money(amount: Decimal) -> Money:
    return Money.of(_decimal(amount))


def _decimal(value: Decimal) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(value)
