from collections.abc import Iterable
from dataclasses import dataclass

from cava.core.shared_kernel.money import Money


@dataclass(frozen=True, slots=True, order=True)
class CouponKey:
    """A coupon as the alerts know it: the source name case-folded, and the code in upper case."""

    source: str
    code: str

    @classmethod
    def of(cls, source: str, code: str) -> CouponKey:
        return cls(source.strip().casefold(), code.strip().upper())


def coupons_lowering(
    previous_total: Money, new_total: Money, applied: Iterable[CouponKey], newly_verified: Iterable[CouponKey]
) -> tuple[CouponKey, ...]:
    """The coupons verified since the previous plan that the new plan applies, if the total is lower (BR-MON-10)."""
    if new_total >= previous_total:
        return ()
    return tuple(sorted(set(applied) & set(newly_verified)))
