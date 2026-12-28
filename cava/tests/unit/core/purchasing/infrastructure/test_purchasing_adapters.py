import uuid

import pytest

from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.in_memory import InMemoryListingRepository
from cava.core.discounts.application.commands.add_coupon import InvalidCoupon
from cava.core.discounts.application.commands.verify_coupon_used import (
    CouponExpiredBeforeUse,
    CouponUseRecorded,
    UnknownCoupon,
    VerifyCouponUsed,
    VerifyCouponUsedError,
)
from cava.core.purchasing.domain.coupon_use import CouponUseOutcome
from cava.core.purchasing.infrastructure.collected_offer_limits import CollectedOfferLimits
from cava.core.purchasing.infrastructure.discounts_coupon_use_verifier import DiscountsCouponUseVerifier
from cava.core.purchasing.infrastructure.in_memory import FakeCouponUseVerifier, InMemoryOfferLimits
from cava.core.shared_kernel.result import Err, Ok, Result
from tests.purchasing_world import NOW


def a_listing(limit: int | None, source: str = "kabum") -> Listing:
    listing_id = ListingId.new()
    return Listing(
        listing_id=listing_id,
        source_id=SourceId(source),
        external_id=str(listing_id.value),
        seller=Seller(source, f"{source}!"),
        url="https://shop.example/1",
        title="Part",
        condition=Condition.NEW,
        per_customer_limit=limit,
    )


def test_the_limit_of_a_collected_listing_is_read_by_its_id() -> None:
    listings = InMemoryListingRepository()
    limited, free = a_listing(2), a_listing(None)
    listings.save(limited)
    listings.save(free)

    found = CollectedOfferLimits(listings).per_customer_limits(
        {str(limited.listing_id.value), str(free.listing_id.value)}
    )

    assert found == {str(limited.listing_id.value): 2}


def test_an_offer_that_is_not_a_listing_or_not_stored_gives_no_limit() -> None:
    listings = InMemoryListingRepository()

    found = CollectedOfferLimits(listings).per_customer_limits({"kabum-ryzen", str(uuid.uuid7()), ""})

    assert found == {}


def test_no_offers_ask_for_no_limits() -> None:
    assert CollectedOfferLimits(InMemoryListingRepository()).per_customer_limits(set()) == {}


class FakeVerifyCouponUsed:
    def __init__(self, answer: Result[CouponUseRecorded, VerifyCouponUsedError]) -> None:
        self.answer = answer
        self.received: list[VerifyCouponUsed] = []

    def handle(self, request: VerifyCouponUsed) -> Result[CouponUseRecorded, VerifyCouponUsedError]:
        self.received.append(request)
        return self.answer


@pytest.mark.parametrize("outcome", ["verified", "already_verified_later", "superseded"])
def test_the_outcome_of_discounts_is_translated(outcome: str) -> None:
    handler = FakeVerifyCouponUsed(Ok(CouponUseRecorded(outcome, None, None)))  # type: ignore[arg-type]

    result = DiscountsCouponUseVerifier(handler).verify("Kabum", "Loja", "TATU10", NOW, "victor", "purchase 1")

    assert result is CouponUseOutcome(outcome)
    assert handler.received == [VerifyCouponUsed("Kabum", "Loja", "TATU10", NOW, "victor", "purchase 1")]


def test_an_unknown_coupon_and_an_expired_one_are_translated() -> None:
    unknown = FakeVerifyCouponUsed(Err(UnknownCoupon("Kabum", None, "X")))
    expired = FakeVerifyCouponUsed(Err(CouponExpiredBeforeUse("Kabum", None, "X")))

    assert (
        DiscountsCouponUseVerifier(unknown).verify("Kabum", None, "X", NOW, "v", "n") is CouponUseOutcome.UNKNOWN_COUPON
    )
    assert (
        DiscountsCouponUseVerifier(expired).verify("Kabum", None, "X", NOW, "v", "n")
        is CouponUseOutcome.EXPIRED_BEFORE_USE
    )


def test_any_other_error_is_raised_so_the_record_reports_a_failure() -> None:
    handler = FakeVerifyCouponUsed(Err(InvalidCoupon("say who verified the coupon")))

    with pytest.raises(ValueError, match="say who verified"):
        DiscountsCouponUseVerifier(handler).verify("Kabum", None, "X", NOW, "", "n")


def test_the_fake_verifier_answers_what_it_was_told_and_remembers_the_calls() -> None:
    fake = FakeCouponUseVerifier({"OLD": CouponUseOutcome.SUPERSEDED})

    assert fake.verify("Kabum", None, "OLD", NOW, "v", "n") is CouponUseOutcome.SUPERSEDED
    assert fake.verify("Kabum", None, "NEW", NOW, "v", "n") is CouponUseOutcome.VERIFIED
    assert [call[2] for call in fake.calls] == ["OLD", "NEW"]


def test_the_fake_limits_answer_only_for_the_offers_that_have_one() -> None:
    limits = InMemoryOfferLimits({"a": 1, "b": 2})

    assert limits.per_customer_limits({"a", "c"}) == {"a": 1}
    assert InMemoryOfferLimits().per_customer_limits({"a"}) == {}
