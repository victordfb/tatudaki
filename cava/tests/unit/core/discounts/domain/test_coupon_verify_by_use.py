from datetime import datetime, timedelta
from decimal import Decimal

from cava.core.discounts.domain.coupon import (
    Coupon,
    CouponCode,
    CouponIsExpired,
    CouponUse,
    CouponUseOutcome,
    CouponVerificationState,
    PercentDiscount,
)
from cava.core.discounts.domain.coupon_event import CouponEventKind
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.result import Err, Ok

ADDED = datetime(2026, 12, 10, 10, 0, tzinfo=BUSINESS_TIME_ZONE)
USED = datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE)


def a_coupon(**terms: object) -> Coupon:
    coupon, _ = Coupon.add(
        **{
            "source": "Kabum",
            "code": CouponCode("TATU10"),
            "discount": PercentDiscount(Decimal("10")),
            "now": ADDED,
            "by": "victor",
            **terms,
        }  # type: ignore[arg-type]
    )
    return coupon


def used(
    coupon: Coupon, at: datetime = USED, last_failure_at: datetime | None = None, note: str | None = None
) -> CouponUse:
    result = coupon.verify_by_use("ana", at, last_failure_at, note)
    assert isinstance(result, Ok), result
    return result.value


def verified_at(at: datetime) -> Coupon:
    result = a_coupon().verify("victor", at)
    assert isinstance(result, Ok)
    return result.value[0]


def test_a_purchase_verifies_an_unverified_coupon_as_of_the_placed_instant() -> None:
    outcome = used(a_coupon(), note="purchase 42")

    assert outcome.outcome is CouponUseOutcome.VERIFIED
    assert outcome.coupon.verification is CouponVerificationState.VERIFIED
    assert outcome.coupon.verified_at == USED
    assert outcome.coupon.verified_until == USED + timedelta(days=7)
    assert outcome.event is not None
    assert (outcome.event.kind, outcome.event.at, outcome.event.by, outcome.event.note) == (
        CouponEventKind.VERIFIED,
        USED,
        "ana",
        "purchase 42",
    )


def test_the_window_runs_seven_days_from_the_placed_instant() -> None:
    placed = datetime(2026, 12, 20, 0, 0, tzinfo=BUSINESS_TIME_ZONE)

    verified = used(a_coupon(), placed).coupon

    assert verified.verified_until == datetime(2026, 12, 27, 0, 0, tzinfo=BUSINESS_TIME_ZONE)
    assert verified.verification_at(datetime(2026, 12, 27, 0, 0, tzinfo=BUSINESS_TIME_ZONE)) is (
        CouponVerificationState.VERIFIED
    )


def test_a_failed_coupon_whose_failure_is_not_after_the_purchase_becomes_verified() -> None:
    failed, _ = a_coupon().mark_failed("victor", USED - timedelta(days=1))

    outcome = used(failed, last_failure_at=USED - timedelta(days=1))

    assert outcome.outcome is CouponUseOutcome.VERIFIED
    assert outcome.coupon.verification is CouponVerificationState.VERIFIED


def test_a_failure_at_the_very_instant_of_the_purchase_does_not_block_it() -> None:
    failed, _ = a_coupon().mark_failed("victor", USED)

    assert used(failed, last_failure_at=USED).outcome is CouponUseOutcome.VERIFIED


def test_a_failure_noted_after_the_purchase_is_not_undone_by_it() -> None:
    failed, _ = a_coupon().mark_failed("victor", USED + timedelta(days=1))

    outcome = used(failed, last_failure_at=USED + timedelta(days=1))

    assert outcome.outcome is CouponUseOutcome.SUPERSEDED
    assert outcome.coupon == failed
    assert outcome.event is None


def test_a_lapsed_verification_is_verified_again() -> None:
    lapsed = verified_at(USED - timedelta(days=30))

    outcome = used(lapsed)

    assert outcome.outcome is CouponUseOutcome.VERIFIED
    assert outcome.coupon.verified_at == USED


def test_a_verification_older_than_the_purchase_moves_forward() -> None:
    older = verified_at(USED - timedelta(hours=1))

    assert used(older).coupon.verified_at == USED


def test_a_verification_at_or_after_the_purchase_is_never_moved_back() -> None:
    at_the_same_time = verified_at(USED)
    later = verified_at(USED + timedelta(days=2))

    for coupon in (at_the_same_time, later):
        outcome = used(coupon)
        assert outcome.outcome is CouponUseOutcome.ALREADY_VERIFIED_LATER
        assert outcome.coupon == coupon
        assert outcome.event is None


def test_a_coupon_that_had_expired_when_it_was_used_is_not_changed() -> None:
    coupon = a_coupon(expires_at=USED - timedelta(seconds=1))

    result = coupon.verify_by_use("ana", USED, None)

    assert isinstance(result, Err)
    assert result.error == CouponIsExpired(coupon.coupon_id, USED - timedelta(seconds=1))


def test_the_last_instant_of_a_coupon_still_counts() -> None:
    coupon = a_coupon(expires_at=USED)

    assert used(coupon).outcome is CouponUseOutcome.VERIFIED


def test_the_outcomes_have_stable_values() -> None:
    assert [outcome.value for outcome in CouponUseOutcome] == ["verified", "already_verified_later", "superseded"]
