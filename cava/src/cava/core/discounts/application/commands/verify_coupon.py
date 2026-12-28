from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from cava.core.discounts.application.commands.add_coupon import InvalidCoupon
from cava.core.shared_kernel.messaging import Command

# Entry modules may import this module, so it carries primitives only, never discounts-domain types.


@dataclass(frozen=True, slots=True)
class CouponNotFound:
    coupon_id: UUID

    @property
    def message(self) -> str:
        return f"coupon {self.coupon_id} does not exist"


@dataclass(frozen=True, slots=True)
class CouponExpired:
    coupon_id: UUID

    @property
    def message(self) -> str:
        return f"coupon {self.coupon_id} has expired and cannot be verified"


type VerifyCouponError = CouponNotFound | CouponExpired | InvalidCoupon


@dataclass(frozen=True, slots=True)
class CouponVerified:
    coupon_id: UUID
    verified_at: datetime
    verified_until: datetime


@dataclass(frozen=True, slots=True)
class VerifyCoupon(Command[CouponVerified, VerifyCouponError]):
    """The code worked at checkout. It counts as verified for 7 days, also for a failed or lapsed coupon."""

    coupon_id: UUID
    recorded_by: str
