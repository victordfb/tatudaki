from datetime import datetime
from typing import Protocol

from cava.core.planning.domain.coupon import Coupon, CouponPriceBaseRule
from cava.core.planning.domain.values import OrderGroup


class CouponCatalog(Protocol):
    def coupons_for(self, order_groups: frozenset[OrderGroup], at: datetime) -> tuple[Coupon, ...]: ...

    def coupon_price_bases_for(self, sources: frozenset[str]) -> tuple[CouponPriceBaseRule, ...]: ...
