from collections.abc import Iterable
from datetime import datetime

from cava.core.discounts.domain.coupon import Coupon, CouponCode, CouponId
from cava.core.discounts.domain.coupon_event import CouponEvent


class InMemoryCouponRepository:
    def __init__(self) -> None:
        self._coupons: dict[CouponId, Coupon] = {}
        self._events: list[CouponEvent] = []

    def add(self, coupon: Coupon, event: CouponEvent) -> None:
        if coupon.coupon_id in self._coupons:
            raise ValueError(f"coupon {coupon.coupon_id.value} was already added")
        self._coupons[coupon.coupon_id] = coupon
        self._events.append(event)

    def get(self, coupon_id: CouponId) -> Coupon | None:
        return self._coupons.get(coupon_id)

    def find_current(self, source: str, seller: str | None, code: CouponCode, at: datetime) -> Coupon | None:
        return next(
            (
                coupon
                for coupon in self._coupons.values()
                if (coupon.source, coupon.seller, coupon.code) == (source, seller, code)
                and not coupon.is_expired_at(at)
            ),
            None,
        )

    def save(self, coupon: Coupon, event: CouponEvent) -> None:
        if coupon.coupon_id not in self._coupons:
            raise ValueError(f"coupon {coupon.coupon_id.value} was never added")
        self._coupons[coupon.coupon_id] = coupon
        self._events.append(event)

    def record_sighting(self, coupon_id: CouponId, at: datetime) -> None:
        coupon = self._coupons.get(coupon_id)
        if coupon is None:
            raise ValueError(f"coupon {coupon_id.value} was never added")
        self._coupons[coupon_id] = coupon.seen_again(at)

    def list_all(self) -> tuple[Coupon, ...]:
        return tuple(self._coupons.values())

    def events_of(self, coupon_ids: Iterable[CouponId]) -> dict[CouponId, tuple[CouponEvent, ...]]:
        events: dict[CouponId, tuple[CouponEvent, ...]] = {}
        for coupon_id in coupon_ids:
            own = [event for event in self._events if event.coupon_id == coupon_id.value]
            events[coupon_id] = tuple(sorted(own, key=lambda event: event.at))  # stable: insertion order breaks ties
        return events
