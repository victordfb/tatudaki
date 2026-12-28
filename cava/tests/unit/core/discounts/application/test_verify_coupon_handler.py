from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest

from cava.core.discounts.application.commands.add_coupon import AddCoupon, InvalidCoupon
from cava.core.discounts.application.commands.verify_coupon import (
    CouponExpired,
    CouponNotFound,
    CouponVerified,
    VerifyCoupon,
)
from cava.core.discounts.application.handlers.add_coupon_handler import AddCouponHandler
from cava.core.discounts.application.handlers.verify_coupon_handler import VerifyCouponHandler
from cava.core.discounts.domain.coupon import CouponId, CouponVerificationState
from cava.core.discounts.domain.coupon_event import CouponEventKind
from cava.core.discounts.infrastructure.in_memory import InMemoryCouponRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.result import Err, Ok

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE)


def add_coupon(repository: InMemoryCouponRepository, clock: FakeClock, **terms: Any) -> CouponId:
    defaults: dict[str, Any] = {"source": "Kabum", "code": "TATU10", "percent": Decimal("10"), "recorded_by": "victor"}
    command = AddCoupon(**(defaults | terms))
    result = AddCouponHandler(repository, clock).handle(command)
    assert isinstance(result, Ok)
    return CouponId(result.value)


def test_verifying_returns_the_time_and_the_end_of_the_window(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    coupon_id = add_coupon(repository, clock)

    result = VerifyCouponHandler(repository, clock).handle(VerifyCoupon(coupon_id.value, "ana"))

    assert result == Ok(CouponVerified(coupon_id.value, NOW, datetime(2026, 12, 27, 10, 0, tzinfo=BUSINESS_TIME_ZONE)))
    coupon = repository.get(coupon_id)
    assert coupon is not None
    assert coupon.verification is CouponVerificationState.VERIFIED
    assert coupon.verified_at == NOW


def test_verifying_records_who_and_when_and_keeps_the_older_events(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    coupon_id = add_coupon(repository, clock)
    clock.set(NOW + timedelta(hours=2))

    VerifyCouponHandler(repository, clock).handle(VerifyCoupon(coupon_id.value, "ana"))

    added, verified = repository.events_of([coupon_id])[coupon_id]
    assert (added.kind, added.by, added.at) == (CouponEventKind.ADDED, "victor", NOW)
    assert (verified.kind, verified.by, verified.at) == (CouponEventKind.VERIFIED, "ana", NOW + timedelta(hours=2))


def test_verifying_again_moves_the_window_and_adds_one_more_event(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    coupon_id = add_coupon(repository, clock)
    handler = VerifyCouponHandler(repository, clock)
    handler.handle(VerifyCoupon(coupon_id.value, "ana"))
    clock.set(NOW + timedelta(days=3))

    result = handler.handle(VerifyCoupon(coupon_id.value, "ana"))

    assert isinstance(result, Ok)
    assert result.value.verified_at == NOW + timedelta(days=3)
    assert result.value.verified_until == NOW + timedelta(days=10)
    events = repository.events_of([coupon_id])[coupon_id]
    assert [event.kind for event in events] == [
        CouponEventKind.ADDED,
        CouponEventKind.VERIFIED,
        CouponEventKind.VERIFIED,
    ]
    assert events[1].at == NOW


def test_verifying_a_failed_coupon_makes_it_verified_and_keeps_the_failure_in_the_history(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    coupon_id = add_coupon(repository, clock)
    coupon = repository.get(coupon_id)
    assert coupon is not None
    failed, event = coupon.mark_failed("victor", NOW)
    repository.save(failed, event)
    clock.set(NOW + timedelta(days=1))

    result = VerifyCouponHandler(repository, clock).handle(VerifyCoupon(coupon_id.value, "ana"))

    assert isinstance(result, Ok)
    after = repository.get(coupon_id)
    assert after is not None
    assert after.verification is CouponVerificationState.VERIFIED
    assert [event.kind for event in repository.events_of([coupon_id])[coupon_id]] == [
        CouponEventKind.ADDED,
        CouponEventKind.FAILED,
        CouponEventKind.VERIFIED,
    ]


def test_verifying_a_lapsed_coupon_verifies_it_again(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    coupon_id = add_coupon(repository, clock)
    handler = VerifyCouponHandler(repository, clock)
    handler.handle(VerifyCoupon(coupon_id.value, "ana"))
    clock.set(NOW + timedelta(days=20))

    result = handler.handle(VerifyCoupon(coupon_id.value, "ana"))

    assert isinstance(result, Ok)
    coupon = repository.get(coupon_id)
    assert coupon is not None
    assert coupon.verification_at(clock.now()) is CouponVerificationState.VERIFIED


def test_an_unknown_id_gives_coupon_not_found(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    unknown = uuid4()

    result = VerifyCouponHandler(repository, clock).handle(VerifyCoupon(unknown, "ana"))

    assert result == Err(CouponNotFound(unknown))


def test_an_expired_coupon_gives_coupon_expired_and_records_no_event(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    coupon_id = add_coupon(repository, clock, expires_on=date(2026, 12, 21))
    clock.set(datetime(2026, 12, 22, 0, 0, tzinfo=BUSINESS_TIME_ZONE))

    result = VerifyCouponHandler(repository, clock).handle(VerifyCoupon(coupon_id.value, "ana"))

    assert result == Err(CouponExpired(coupon_id.value))
    coupon = repository.get(coupon_id)
    assert coupon is not None
    assert coupon.verification is CouponVerificationState.UNVERIFIED
    assert len(repository.events_of([coupon_id])[coupon_id]) == 1


def test_a_coupon_can_be_verified_on_the_last_instant_of_its_expiry_day(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    coupon_id = add_coupon(repository, clock, expires_on=date(2026, 12, 21))
    clock.set(datetime(2026, 12, 21, 23, 59, 59, 999999, tzinfo=BUSINESS_TIME_ZONE))

    assert isinstance(VerifyCouponHandler(repository, clock).handle(VerifyCoupon(coupon_id.value, "ana")), Ok)


@pytest.mark.parametrize("recorded_by", ["", "  "])
def test_a_blank_recorded_by_is_refused_and_records_nothing(
    recorded_by: str, clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    coupon_id = add_coupon(repository, clock)

    result = VerifyCouponHandler(repository, clock).handle(VerifyCoupon(coupon_id.value, recorded_by))

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidCoupon)
    assert len(repository.events_of([coupon_id])[coupon_id]) == 1
