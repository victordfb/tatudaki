from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest

from cava.core.discounts.domain.coupon import (
    VERIFICATION_WINDOW,
    AmountDiscount,
    Coupon,
    CouponCode,
    CouponId,
    CouponIsExpired,
    CouponMinimum,
    CouponProvenance,
    CouponVerificationState,
    FreeShippingDiscount,
    MinimumBase,
    PercentDiscount,
)
from cava.core.discounts.domain.coupon_event import CouponEvent, CouponEventKind
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE)
ONE_MICROSECOND = timedelta(microseconds=1)


def a_coupon(**terms: object) -> Coupon:
    coupon, _ = Coupon.add(
        **{
            "source": "Kabum",
            "code": CouponCode("tatu10"),
            "discount": PercentDiscount(Decimal("10")),
            "now": NOW,
            "by": "victor",
            **terms,
        }  # type: ignore[arg-type]
    )
    return coupon


def verified_coupon(at: datetime = NOW) -> Coupon:
    result = a_coupon().verify("victor", at)
    assert isinstance(result, Ok)
    return result.value[0]


@pytest.mark.parametrize(("text", "code"), [("tatu10", "TATU10"), ("  Tatu10 ", "TATU10"), ("PICH5", "PICH5")])
def test_a_code_is_stripped_and_upper_cased(text: str, code: str) -> None:
    assert CouponCode(text).value == code


@pytest.mark.parametrize("text", ["", "   ", "TATU 10", "TA\tTU"])
def test_a_blank_code_or_one_with_whitespace_is_refused(text: str) -> None:
    with pytest.raises(ValueError, match="coupon code"):
        CouponCode(text)


@pytest.mark.parametrize("percent", [Decimal(0), Decimal(100), Decimal(-1), Decimal("100.01")])
def test_a_percent_must_be_between_zero_and_one_hundred_exclusive(percent: Decimal) -> None:
    with pytest.raises(ValueError, match="between 0 and 100"):
        PercentDiscount(percent)


@pytest.mark.parametrize("percent", [Decimal("0.01"), Decimal("99.99")])
def test_a_percent_just_inside_the_range_is_accepted(percent: Decimal) -> None:
    assert PercentDiscount(percent).percent == percent


@pytest.mark.parametrize("cap", ["0.00", "-1.00"])
def test_a_cap_must_be_positive(cap: str) -> None:
    with pytest.raises(ValueError, match="cap must be positive"):
        PercentDiscount(Decimal("10"), Money.of(cap))


@pytest.mark.parametrize("amount", ["0.00", "-5.00"])
def test_a_fixed_amount_must_be_positive(amount: str) -> None:
    with pytest.raises(ValueError, match="must be positive"):
        AmountDiscount(Money.of(amount))


@pytest.mark.parametrize("amount", ["0.00", "-5.00"])
def test_a_minimum_must_be_positive(amount: str) -> None:
    with pytest.raises(ValueError, match="minimum must be positive"):
        CouponMinimum(Money.of(amount), MinimumBase.WHOLE_ORDER)


def test_a_minimum_always_names_its_base() -> None:
    with pytest.raises(TypeError):
        CouponMinimum(Money.of("100.00"))  # type: ignore[call-arg]


def test_eligible_products_may_not_be_an_empty_set() -> None:
    with pytest.raises(ValueError, match="empty set of eligible products"):
        a_coupon(eligible_product_ids=frozenset())


def test_a_blank_cashback_provider_is_refused() -> None:
    with pytest.raises(ValueError, match="cashback provider"):
        a_coupon(cashback_provider="  ")


def test_a_blank_source_or_seller_is_refused() -> None:
    with pytest.raises(ValueError, match="source"):
        a_coupon(source=" ")
    with pytest.raises(ValueError, match="seller"):
        a_coupon(seller=" ")


def test_a_naive_expiry_is_refused() -> None:
    with pytest.raises(ValueError, match="naive"):
        a_coupon(expires_at=datetime(2026, 12, 31, 23, 59))


def test_a_new_coupon_is_unverified_and_has_one_added_event() -> None:
    coupon, event = Coupon.add(
        source="Kabum", code=CouponCode("tatu10"), discount=PercentDiscount(Decimal("10")), now=NOW, by="victor"
    )

    assert coupon.verification is CouponVerificationState.UNVERIFIED
    assert coupon.verified_at is None
    assert coupon.verified_until is None
    assert coupon.provenance is CouponProvenance.MANUAL
    assert coupon.added_at == NOW
    assert event == CouponEvent(coupon.coupon_id.value, CouponEventKind.ADDED, NOW, "victor")
    assert isinstance(coupon.coupon_id.value, UUID)


@pytest.mark.parametrize("provenance", [CouponProvenance.ACCOUNT, CouponProvenance.SCRAPED])
def test_account_and_scraped_coupons_start_unverified(provenance: CouponProvenance) -> None:
    coupon = a_coupon(provenance=provenance)

    assert coupon.provenance is provenance
    assert coupon.verification is CouponVerificationState.UNVERIFIED


def test_every_new_coupon_has_its_own_id() -> None:
    assert a_coupon().coupon_id != a_coupon().coupon_id
    assert CouponId.new() != CouponId.new()


def test_a_coupon_is_immutable() -> None:
    with pytest.raises(FrozenInstanceError):
        a_coupon().verification = CouponVerificationState.VERIFIED  # type: ignore[misc]


def test_a_verified_state_without_a_time_is_refused() -> None:
    with pytest.raises(ValueError, match="without a verification time"):
        Coupon(
            CouponId.new(),
            "Kabum",
            CouponCode("A"),
            FreeShippingDiscount(),
            NOW,
            verification=CouponVerificationState.VERIFIED,
        )


def test_the_window_is_seven_days() -> None:
    assert timedelta(days=7) == VERIFICATION_WINDOW


def test_verify_sets_the_time_and_the_window_and_returns_the_event() -> None:
    coupon = a_coupon()

    result = coupon.verify("ana", NOW)

    assert isinstance(result, Ok)
    verified, event = result.value
    assert verified.verification is CouponVerificationState.VERIFIED
    assert verified.verified_at == NOW
    assert verified.verified_until == datetime(2026, 12, 27, 10, 0, tzinfo=BUSINESS_TIME_ZONE)
    assert event == CouponEvent(coupon.coupon_id.value, CouponEventKind.VERIFIED, NOW, "ana")
    assert coupon.verification is CouponVerificationState.UNVERIFIED


def test_the_end_of_the_window_is_inclusive() -> None:
    coupon = verified_coupon()
    end = NOW + VERIFICATION_WINDOW

    assert coupon.verification_at(NOW) is CouponVerificationState.VERIFIED
    assert coupon.verification_at(end) is CouponVerificationState.VERIFIED
    assert coupon.verification_at(end + ONE_MICROSECOND) is CouponVerificationState.UNVERIFIED


def test_a_lapsed_verification_keeps_its_stored_state_and_dates() -> None:
    coupon = verified_coupon()

    assert coupon.verification is CouponVerificationState.VERIFIED
    assert coupon.verification_at(NOW + timedelta(days=30)) is CouponVerificationState.UNVERIFIED
    assert coupon.verified_until == NOW + VERIFICATION_WINDOW


def test_an_unverified_coupon_stays_unverified_at_any_instant() -> None:
    assert a_coupon().verification_at(NOW + timedelta(days=100)) is CouponVerificationState.UNVERIFIED


def test_marking_failed_wins_over_a_window_and_never_lapses() -> None:
    failed, event = verified_coupon().mark_failed("victor", NOW + timedelta(hours=1), "no checkout")

    assert failed.verification is CouponVerificationState.FAILED
    assert failed.verification_at(NOW) is CouponVerificationState.FAILED
    assert failed.verification_at(NOW + timedelta(days=365)) is CouponVerificationState.FAILED
    assert failed.verified_at == NOW
    assert failed.verified_until is None
    assert event.kind is CouponEventKind.FAILED
    assert event.note == "no checkout"
    assert event.at == NOW + timedelta(hours=1)


def test_marking_a_failed_coupon_failed_again_gives_another_event_and_the_same_state() -> None:
    failed, _ = a_coupon().mark_failed("victor", NOW)

    again, event = failed.mark_failed("ana", NOW + timedelta(hours=1))

    assert again == failed
    assert event.by == "ana"


def test_verifying_a_failed_coupon_makes_it_verified_again() -> None:
    failed, _ = a_coupon().mark_failed("victor", NOW)
    later = NOW + timedelta(days=1)

    result = failed.verify("ana", later)

    assert isinstance(result, Ok)
    verified, event = result.value
    assert verified.verification is CouponVerificationState.VERIFIED
    assert verified.verified_at == later
    assert event.kind is CouponEventKind.VERIFIED


def test_verifying_again_moves_the_window() -> None:
    first = verified_coupon()
    later = NOW + timedelta(days=5)

    result = first.verify("ana", later)

    assert isinstance(result, Ok)
    assert result.value[0].verified_at == later
    assert result.value[0].verified_until == later + VERIFICATION_WINDOW


def test_expiry_is_inclusive_to_the_last_instant() -> None:
    last = datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=BUSINESS_TIME_ZONE)
    coupon = a_coupon(expires_at=last)

    assert not coupon.is_expired_at(last)
    assert coupon.is_expired_at(last + ONE_MICROSECOND)
    assert not a_coupon().is_expired_at(NOW + timedelta(days=10_000))


def test_an_expired_coupon_cannot_be_verified() -> None:
    last = datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=BUSINESS_TIME_ZONE)
    coupon = a_coupon(expires_at=last)

    result = coupon.verify("victor", last + ONE_MICROSECOND)

    assert result == Err(CouponIsExpired(coupon.coupon_id, last))
    assert isinstance(coupon.verify("victor", last), Ok)


def test_an_expired_coupon_can_be_marked_failed() -> None:
    last = datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=BUSINESS_TIME_ZONE)
    coupon = a_coupon(expires_at=last)

    failed, _ = coupon.mark_failed("victor", last + timedelta(days=1))

    assert failed.verification is CouponVerificationState.FAILED


def test_an_event_needs_who_and_an_aware_time() -> None:
    with pytest.raises(ValueError, match="who"):
        CouponEvent(CouponId.new().value, CouponEventKind.ADDED, NOW, "  ")
    with pytest.raises(ValueError, match="naive"):
        CouponEvent(CouponId.new().value, CouponEventKind.ADDED, datetime(2026, 12, 20, 10), "victor")


def test_an_event_trims_who_and_drops_a_blank_note() -> None:
    event = CouponEvent(CouponId.new().value, CouponEventKind.FAILED, NOW, " victor ", "  ")

    assert event.by == "victor"
    assert event.note is None


def test_an_event_is_immutable() -> None:
    event = CouponEvent(CouponId.new().value, CouponEventKind.ADDED, NOW, "victor")

    with pytest.raises(FrozenInstanceError):
        event.by = "other"  # type: ignore[misc]


SEEN = datetime(2026, 12, 28, 9, 0, tzinfo=BUSINESS_TIME_ZONE)


def test_a_coupon_added_by_hand_has_no_origin_and_was_never_seen() -> None:
    coupon = a_coupon()

    assert (coupon.origin, coupon.first_seen_at, coupon.last_seen_at) == (None, None, None)


def test_a_coupon_added_with_an_origin_and_a_seen_time_carries_them() -> None:
    coupon = a_coupon(origin=" pichau-promotions ", seen_at=SEEN, provenance=CouponProvenance.SCRAPED)

    assert (coupon.origin, coupon.first_seen_at, coupon.last_seen_at) == ("pichau-promotions", SEEN, SEEN)
    assert coupon.verification is CouponVerificationState.UNVERIFIED


def test_a_blank_origin_is_refused() -> None:
    with pytest.raises(ValueError, match="origin"):
        a_coupon(origin="  ")


def test_the_seen_times_are_both_set_or_both_none() -> None:
    with pytest.raises(ValueError, match="first and last seen"):
        replace(a_coupon(), first_seen_at=SEEN)
    with pytest.raises(ValueError, match="first and last seen"):
        replace(a_coupon(), last_seen_at=SEEN)


def test_last_seen_cannot_be_before_first_seen_and_naive_times_are_refused() -> None:
    with pytest.raises(ValueError, match="before"):
        replace(a_coupon(), first_seen_at=SEEN, last_seen_at=SEEN - ONE_MICROSECOND)
    with pytest.raises(ValueError, match="naive"):
        replace(a_coupon(), first_seen_at=datetime(2026, 12, 28, 9), last_seen_at=datetime(2026, 12, 28, 9))


def test_seen_again_only_moves_last_seen_forward() -> None:
    coupon = a_coupon(origin="pichau-promotions", seen_at=SEEN)

    later = coupon.seen_again(SEEN + timedelta(days=1))

    assert (later.first_seen_at, later.last_seen_at) == (SEEN, SEEN + timedelta(days=1))
    assert replace(later, last_seen_at=SEEN) == coupon


def test_seen_again_never_moves_last_seen_back() -> None:
    coupon = a_coupon(origin="pichau-promotions", seen_at=SEEN).seen_again(SEEN + timedelta(days=2))

    earlier = coupon.seen_again(SEEN + timedelta(days=1))

    assert earlier == coupon


def test_seen_again_on_a_coupon_never_seen_sets_both_times() -> None:
    seen = a_coupon().seen_again(SEEN)

    assert (seen.first_seen_at, seen.last_seen_at) == (SEEN, SEEN)


def test_seen_again_keeps_terms_verification_and_expiry() -> None:
    coupon = verified_coupon()

    seen = coupon.seen_again(SEEN)

    assert replace(seen, first_seen_at=None, last_seen_at=None) == coupon
