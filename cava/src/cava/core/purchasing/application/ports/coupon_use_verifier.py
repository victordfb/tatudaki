from datetime import datetime
from typing import Protocol

from cava.core.purchasing.domain.coupon_use import CouponUseOutcome


class CouponUseVerifier(Protocol):
    def verify(
        self, source: str, seller: str | None, code: str, used_at: datetime, by: str, note: str
    ) -> CouponUseOutcome: ...
