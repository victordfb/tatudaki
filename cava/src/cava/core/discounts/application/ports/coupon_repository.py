from collections.abc import Iterable
from datetime import datetime
from typing import Protocol

from cava.core.discounts.domain.coupon import Coupon, CouponCode, CouponId
from cava.core.discounts.domain.coupon_event import CouponEvent

# Append-only on purpose: coupons and their events are never deleted (BR-DSC-14), so the port has no delete.


class CouponRepository(Protocol):
    def add(self, coupon: Coupon, event: CouponEvent) -> None:
        """Stores a new coupon and its first event together."""
        ...

    def get(self, coupon_id: CouponId) -> Coupon | None: ...

    def find_current(self, source: str, seller: str | None, code: CouponCode, at: datetime) -> Coupon | None:
        """The coupon of this source, seller and code that is not expired at `at`."""
        ...

    def save(self, coupon: Coupon, event: CouponEvent) -> None:
        """Writes the new state of a stored coupon and appends the event that caused it, together."""
        ...

    def record_sighting(self, coupon_id: CouponId, at: datetime) -> None:
        """Moves the coupon's last seen time to `at`, never back; no event, terms and verification stay."""
        ...

    def list_all(self) -> tuple[Coupon, ...]: ...

    def events_of(self, coupon_ids: Iterable[CouponId]) -> dict[CouponId, tuple[CouponEvent, ...]]:
        """Each coupon's events, oldest first; a coupon without events maps to an empty tuple."""
        ...
