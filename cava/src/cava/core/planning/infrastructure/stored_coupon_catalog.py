from collections.abc import Iterable
from datetime import datetime

from cava.core.discounts.application.ports.coupon_repository import CouponRepository
from cava.core.discounts.domain.coupon import (
    AmountDiscount,
    CouponDiscount,
    CouponVerificationState,
    FreeShippingDiscount,
    PercentDiscount,
)
from cava.core.discounts.domain.coupon import Coupon as StoredCoupon
from cava.core.planning.domain.coupon import (
    AmountOff,
    Coupon,
    CouponCode,
    CouponMinimum,
    CouponMinimumBase,
    CouponPriceBaseRule,
    CouponVerification,
    FreeShipping,
    PercentOff,
)
from cava.core.planning.domain.coupon import CouponDiscount as PlanningDiscount
from cava.core.planning.domain.values import OrderGroup, ProductId
from cava.core.shared_kernel.money import Money


class StoredCouponCatalog:
    """Plans with the coupons that Discounts stores; the verification is read at the planning instant (BR-DSC-4).

    Failed coupons are passed on so planning drops them in one place; expired ones are left out.
    """

    def __init__(self, coupons: CouponRepository, price_bases: Iterable[CouponPriceBaseRule] = ()) -> None:
        self._coupons = coupons
        self._price_bases = tuple(price_bases)

    def coupons_for(self, order_groups: frozenset[OrderGroup], at: datetime) -> tuple[Coupon, ...]:
        return tuple(
            _planning_coupon_of(coupon, at)
            for coupon in self._coupons.list_all()
            if OrderGroup(coupon.source, coupon.seller) in order_groups and not coupon.is_expired_at(at)
        )

    def coupon_price_bases_for(self, sources: frozenset[str]) -> tuple[CouponPriceBaseRule, ...]:
        return tuple(rule for rule in self._price_bases if rule.source in sources)


def _planning_coupon_of(coupon: StoredCoupon, at: datetime) -> Coupon:
    minimum = None
    if coupon.minimum is not None:
        minimum = CouponMinimum(Money.of(coupon.minimum.amount.amount), CouponMinimumBase(coupon.minimum.base.value))
    eligible = coupon.eligible_product_ids
    return Coupon(
        code=CouponCode(coupon.code.value),
        order_group=OrderGroup(coupon.source, coupon.seller),
        discount=_discount_of(coupon.discount),
        minimum=minimum,
        eligible_products=None if eligible is None else frozenset(ProductId(product_id) for product_id in eligible),
        stackable=coupon.stackable,
        multi_use=coupon.multi_use,
        expires_at=coupon.expires_at,
        verification=_verification_of(coupon.verification_at(at)),
        eligibility_known=coupon.eligibility_known,
        cashback_provider=coupon.cashback_provider,
    )


def _discount_of(discount: CouponDiscount) -> PlanningDiscount:
    match discount:
        case PercentDiscount(percent=percent, cap=cap):
            return PercentOff(percent, cap)
        case AmountDiscount(amount=amount):
            return AmountOff(amount)
        case FreeShippingDiscount():
            return FreeShipping()


def _verification_of(state: CouponVerificationState) -> CouponVerification:
    return CouponVerification(state.value)
