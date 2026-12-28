from dataclasses import dataclass
from uuid import UUID

from cava.core.discounts.application.commands.add_coupon import InvalidCoupon
from cava.core.discounts.application.commands.verify_coupon import CouponNotFound
from cava.core.shared_kernel.messaging import Command

# Entry modules may import this module, so it carries primitives only, never discounts-domain types.

type MarkCouponFailedError = CouponNotFound | InvalidCoupon


@dataclass(frozen=True, slots=True)
class MarkCouponFailed(Command[None, MarkCouponFailedError]):
    """The code did not work at checkout. The coupon stays failed until someone verifies it again."""

    coupon_id: UUID
    recorded_by: str
    note: str | None = None
