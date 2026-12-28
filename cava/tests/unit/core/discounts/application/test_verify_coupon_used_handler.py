from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from cava.core.discounts.application.commands.add_coupon import AddCoupon, InvalidCoupon
from cava.core.discounts.application.commands.mark_coupon_failed import MarkCouponFailed
from cava.core.discounts.application.commands.verify_coupon import VerifyCoupon
from cava.core.discounts.application.commands.verify_coupon_used import (
    CouponExpiredBeforeUse,
    CouponUseRecorded,
    UnknownCoupon,
    VerifyCouponUsed,
)
from cava.core.discounts.application.handlers.add_coupon_handler import AddCouponHandler
from cava.core.discounts.application.handlers.mark_coupon_failed_handler import MarkCouponFailedHandler
from cava.core.discounts.application.handlers.verify_coupon_handler import VerifyCouponHandler
from cava.core.discounts.application.handlers.verify_coupon_used_handler import VerifyCouponUsedHandler
from cava.core.discounts.domain.coupon import CouponId, CouponVerificationState
from cava.core.discounts.domain.coupon_event import CouponEventKind
from cava.core.discounts.infrastructure.in_memory import InMemoryCouponRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.result import Err, Ok

ADDED = datetime(2026, 12, 10, 10, 0, tzinfo=BUSINESS_TIME_ZONE)
USED = datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE)


def add_coupon(repository: InMemoryCouponRepository, clock: FakeClock, **terms: Any) -> CouponId:
    defaults: dict[str, Any] = {"source": "Kabum", "code": "TATU10", "percent": Decimal("10"), "recorded_by": "victor"}
    result = AddCouponHandler(repository, clock).handle(AddCoupon(**(defaults | terms)))
    assert isinstance(result, Ok)
    return CouponId(result.value)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(ADDED)


@pytest.fixture
def repository() -> InMemoryCouponRepository:
    return InMemoryCouponRepository()


def use(repository: InMemoryCouponRepository, **changes: Any) -> Any:
    defaults: dict[str, Any] = {
        "source": "Kabum",
        "seller": None,
        "code": "TATU10",
        "used_at": USED,
        "recorded_by": "ana",
        "note": "purchase 42",
    }
    return VerifyCouponUsedHandler(repository).handle(VerifyCouponUsed(**(defaults | changes)))


def test_a_coupon_used_in_a_purchase_is_verified_until_seven_days_after_the_use(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    coupon_id = add_coupon(repository, clock)

    result = use(repository)

    assert result == Ok(CouponUseRecorded("verified", USED, datetime(2026, 12, 27, 10, 0, tzinfo=BUSINESS_TIME_ZONE)))
    coupon = repository.get(coupon_id)
    assert coupon is not None
    assert coupon.verification is CouponVerificationState.VERIFIED
    assert (coupon.verified_at, coupon.verified_until) == (USED, USED + timedelta(days=7))
    last = repository.events_of([coupon_id])[coupon_id][-1]
    assert (last.kind, last.at, last.by, last.note) == (CouponEventKind.VERIFIED, USED, "ana", "purchase 42")


def test_the_code_is_found_whatever_its_case_and_spaces(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    add_coupon(repository, clock)

    assert isinstance(use(repository, code=" tatu10 "), Ok)


def test_the_source_and_the_seller_must_match_exactly(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    add_coupon(repository, clock, seller="Loja X")

    assert use(repository, seller=None) == Err(UnknownCoupon("Kabum", None, "TATU10"))
    assert use(repository, seller="Loja Y") == Err(UnknownCoupon("Kabum", "Loja Y", "TATU10"))
    assert use(repository, source="Pichau", seller="Loja X") == Err(UnknownCoupon("Pichau", "Loja X", "TATU10"))
    assert isinstance(use(repository, seller=" Loja X "), Ok)


def test_an_unknown_code_is_reported_and_nothing_is_created(repository: InMemoryCouponRepository) -> None:
    result = use(repository, code="NOPE")

    assert result == Err(UnknownCoupon("Kabum", None, "NOPE"))
    assert repository.list_all() == ()
    assert "NOPE" in UnknownCoupon("Kabum", None, "NOPE").message


def test_a_coupon_that_had_expired_before_the_use_is_reported_and_not_changed(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    coupon_id = add_coupon(repository, clock, expires_on=datetime(2026, 12, 19, tzinfo=BUSINESS_TIME_ZONE).date())

    result = use(repository)

    assert result == Err(CouponExpiredBeforeUse("Kabum", None, "TATU10"))
    coupon = repository.get(coupon_id)
    assert coupon is not None
    assert coupon.verification is CouponVerificationState.UNVERIFIED
    assert "expired" in CouponExpiredBeforeUse("Kabum", None, "TATU10").message


def test_a_later_verification_is_left_as_it_is(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    coupon_id = add_coupon(repository, clock)
    clock.set(USED + timedelta(days=2))
    VerifyCouponHandler(repository, clock).handle(VerifyCoupon(coupon_id.value, "ana"))

    result = use(repository)

    assert result == Ok(CouponUseRecorded("already_verified_later", USED + timedelta(days=2), USED + timedelta(days=9)))
    assert len(repository.events_of([coupon_id])[coupon_id]) == 2


def test_a_failure_noted_after_the_use_stays(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    coupon_id = add_coupon(repository, clock)
    clock.set(USED + timedelta(days=1))
    MarkCouponFailedHandler(repository, clock).handle(MarkCouponFailed(coupon_id.value, "victor", "no checkout"))

    result = use(repository)

    assert result == Ok(CouponUseRecorded("superseded", None, None))
    coupon = repository.get(coupon_id)
    assert coupon is not None
    assert coupon.verification is CouponVerificationState.FAILED


def test_a_failure_before_the_use_is_overcome_by_it(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    coupon_id = add_coupon(repository, clock)
    clock.set(USED - timedelta(days=1))
    MarkCouponFailedHandler(repository, clock).handle(MarkCouponFailed(coupon_id.value, "victor"))

    result = use(repository)

    assert isinstance(result, Ok)
    assert result.value.outcome == "verified"
    coupon = repository.get(coupon_id)
    assert coupon is not None
    assert coupon.verification is CouponVerificationState.VERIFIED


def test_the_event_notes_the_purchase_and_a_missing_note_is_none(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    coupon_id = add_coupon(repository, clock)

    use(repository, note=None)

    assert repository.events_of([coupon_id])[coupon_id][-1].note is None


@pytest.mark.parametrize(
    "changes",
    [{"recorded_by": " "}, {"used_at": datetime(2026, 12, 20, 10, 0)}, {"code": "TA TU"}, {"code": ""}],
)
def test_invalid_requests_are_refused(
    clock: FakeClock, repository: InMemoryCouponRepository, changes: dict[str, Any]
) -> None:
    coupon_id = add_coupon(repository, clock)

    result = use(repository, **changes)

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidCoupon)
    coupon = repository.get(coupon_id)
    assert coupon is not None
    assert coupon.verification is CouponVerificationState.UNVERIFIED
