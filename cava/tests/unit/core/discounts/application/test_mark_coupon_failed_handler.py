from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest

from cava.core.discounts.application.commands.add_coupon import AddCoupon, InvalidCoupon
from cava.core.discounts.application.commands.mark_coupon_failed import MarkCouponFailed
from cava.core.discounts.application.commands.verify_coupon import CouponNotFound, VerifyCoupon
from cava.core.discounts.application.handlers.add_coupon_handler import AddCouponHandler
from cava.core.discounts.application.handlers.mark_coupon_failed_handler import MarkCouponFailedHandler
from cava.core.discounts.application.handlers.verify_coupon_handler import VerifyCouponHandler
from cava.core.discounts.domain.coupon import CouponId, CouponVerificationState
from cava.core.discounts.domain.coupon_event import CouponEventKind
from cava.core.discounts.infrastructure.in_memory import InMemoryCouponRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.result import Err, Ok

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE)


def add_coupon(repository: InMemoryCouponRepository, clock: FakeClock, **terms: Any) -> CouponId:
    defaults: dict[str, Any] = {
        "source": "Pichau",
        "code": "PICH5",
        "amount": Decimal("60.00"),
        "recorded_by": "victor",
    }
    command = AddCoupon(**(defaults | terms))
    result = AddCouponHandler(repository, clock).handle(command)
    assert isinstance(result, Ok)
    return CouponId(result.value)


def test_marking_failed_records_who_when_and_the_note(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    coupon_id = add_coupon(repository, clock)
    clock.set(datetime(2026, 12, 20, 11, 0, tzinfo=BUSINESS_TIME_ZONE))

    result = MarkCouponFailedHandler(repository, clock).handle(
        MarkCouponFailed(coupon_id.value, "victor", "no checkout")
    )

    assert result == Ok(None)
    coupon = repository.get(coupon_id)
    assert coupon is not None
    assert coupon.verification is CouponVerificationState.FAILED
    last = repository.events_of([coupon_id])[coupon_id][-1]
    assert last.kind is CouponEventKind.FAILED
    assert last.by == "victor"
    assert last.at == datetime(2026, 12, 20, 11, 0, tzinfo=BUSINESS_TIME_ZONE)
    assert last.note == "no checkout"


def test_the_note_is_optional(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    coupon_id = add_coupon(repository, clock)

    MarkCouponFailedHandler(repository, clock).handle(MarkCouponFailed(coupon_id.value, "victor"))

    assert repository.events_of([coupon_id])[coupon_id][-1].note is None


def test_a_verified_coupon_that_fails_keeps_its_verified_at_but_has_no_window(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    coupon_id = add_coupon(repository, clock)
    VerifyCouponHandler(repository, clock).handle(VerifyCoupon(coupon_id.value, "ana"))
    clock.set(NOW + timedelta(hours=1))

    MarkCouponFailedHandler(repository, clock).handle(MarkCouponFailed(coupon_id.value, "victor"))

    coupon = repository.get(coupon_id)
    assert coupon is not None
    assert coupon.verification is CouponVerificationState.FAILED
    assert coupon.verified_at == NOW
    assert coupon.verified_until is None
    assert [event.kind for event in repository.events_of([coupon_id])[coupon_id]] == [
        CouponEventKind.ADDED,
        CouponEventKind.VERIFIED,
        CouponEventKind.FAILED,
    ]


def test_marking_an_already_failed_coupon_is_accepted_and_adds_an_event(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    coupon_id = add_coupon(repository, clock)
    handler = MarkCouponFailedHandler(repository, clock)
    handler.handle(MarkCouponFailed(coupon_id.value, "victor"))
    clock.set(NOW + timedelta(hours=1))

    result = handler.handle(MarkCouponFailed(coupon_id.value, "ana", "again"))

    assert result == Ok(None)
    coupon = repository.get(coupon_id)
    assert coupon is not None
    assert coupon.verification is CouponVerificationState.FAILED
    events = repository.events_of([coupon_id])[coupon_id]
    assert [event.kind for event in events] == [CouponEventKind.ADDED, CouponEventKind.FAILED, CouponEventKind.FAILED]
    assert events[-1].by == "ana"


def test_an_expired_coupon_can_be_marked_failed(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    coupon_id = add_coupon(repository, clock, expires_on=date(2026, 12, 21))
    clock.set(datetime(2026, 12, 25, 0, 0, tzinfo=BUSINESS_TIME_ZONE))

    result = MarkCouponFailedHandler(repository, clock).handle(MarkCouponFailed(coupon_id.value, "victor"))

    assert result == Ok(None)


def test_an_unknown_id_gives_coupon_not_found(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    unknown = uuid4()

    result = MarkCouponFailedHandler(repository, clock).handle(MarkCouponFailed(unknown, "victor"))

    assert result == Err(CouponNotFound(unknown))


@pytest.mark.parametrize("recorded_by", ["", "   "])
def test_a_blank_recorded_by_is_refused_and_records_nothing(
    recorded_by: str, clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    coupon_id = add_coupon(repository, clock)

    result = MarkCouponFailedHandler(repository, clock).handle(MarkCouponFailed(coupon_id.value, recorded_by))

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidCoupon)
    coupon = repository.get(coupon_id)
    assert coupon is not None
    assert coupon.verification is CouponVerificationState.UNVERIFIED
    assert len(repository.events_of([coupon_id])[coupon_id]) == 1
