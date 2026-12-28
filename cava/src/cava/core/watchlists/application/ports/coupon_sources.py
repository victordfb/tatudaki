from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from cava.core.watchlists.domain.coupon_lowering import CouponKey


@dataclass(frozen=True, slots=True)
class CouponUse:
    """A coupon with the source name as people read it."""

    key: CouponKey
    source_name: str
    code: str


class AppliedCoupons(Protocol):
    def of_plan(self, plan_id: UUID) -> tuple[CouponUse, ...]:
        """The coupons the plan's orders apply, free-shipping ones too."""
        ...


class VerifiedCoupons(Protocol):
    def verified_between(self, after: datetime, until: datetime) -> tuple[CouponUse, ...]:
        """The coupons verified after `after` (excluded) up to `until` (included)."""
        ...
