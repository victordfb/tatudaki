from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from cava.core.discounts.application.commands.add_coupon import InvalidCoupon
from cava.core.shared_kernel.messaging import Command

# Entry modules may import this module, so it carries primitives only, never discounts-domain types.


@dataclass(frozen=True, slots=True)
class UnknownCoupon:
    source: str
    seller: str | None
    code: str

    @property
    def message(self) -> str:
        return f"no coupon {self.code} is stored for {self.source}"


@dataclass(frozen=True, slots=True)
class CouponExpiredBeforeUse:
    source: str
    seller: str | None
    code: str

    @property
    def message(self) -> str:
        return f"coupon {self.code} of {self.source} had expired when it was used"


type VerifyCouponUsedError = UnknownCoupon | CouponExpiredBeforeUse | InvalidCoupon


@dataclass(frozen=True, slots=True)
class CouponUseRecorded:
    """`verified`: the coupon is verified as of the use; the others changed nothing."""

    outcome: Literal["verified", "already_verified_later", "superseded"]
    verified_at: datetime | None
    verified_until: datetime | None


@dataclass(frozen=True, slots=True)
class VerifyCouponUsed(Command[CouponUseRecorded, VerifyCouponUsedError]):
    """A purchase placed at `used_at` used the code and it worked (BR-DSC-4).

    The coupon is found by source, seller (None: the source sells) and code. A later verification stays, and so does a
    failure noted after the use.
    """

    source: str
    seller: str | None
    code: str
    used_at: datetime
    recorded_by: str
    note: str | None = None
