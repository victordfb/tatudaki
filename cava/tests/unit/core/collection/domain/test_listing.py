import dataclasses
from datetime import UTC, datetime

import pytest

from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, ListingKey, Seller
from cava.core.collection.domain.observation import ObservedListing
from cava.core.collection.domain.source import SourceId
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money

TERABYTE = SourceId("terabyte")
NOW = datetime(2026, 12, 27, 14, 0, tzinfo=UTC)
EARLIER_CODES = ListingIdentifiers("0730143314442", "AMD", "7600", "100-100001015BOX")


def observed(
    *,
    external_id: str = "42",
    seller: Seller | None = None,
    title: str = "Ryzen",
    url: str = "https://terabyte.example/42",
    condition: Condition = Condition.NEW,
    limit: int | None = 2,
    identifiers: ListingIdentifiers = EARLIER_CODES,
) -> ObservedListing:
    return ObservedListing(
        source_id=TERABYTE,
        external_id=external_id,
        seller=seller or Seller("terabyte", "Terabyte"),
        url=url,
        title=title,
        condition=condition,
        card_price=Money.of("10.00"),
        pix_price=None,
        stock=None,
        seen_at=NOW,
        per_customer_limit=limit,
        identifiers=identifiers,
    )


def test_a_first_seen_listing_is_open_and_not_matched_to_a_product() -> None:
    listing = Listing.first_seen(observed())

    assert listing.is_open
    assert listing.product_id is None
    assert listing.key == ListingKey(TERABYTE, "terabyte", "42")
    assert (listing.title, listing.per_customer_limit, listing.identifiers) == ("Ryzen", 2, EARLIER_CODES)


def test_an_update_takes_the_latest_details_and_keeps_the_identity() -> None:
    first = Listing.first_seen(observed())

    updated = first.updated_from(
        observed(
            seller=Seller("terabyte", "Terabyte Shop", "4.9"),
            title="Ryzen 5 7600",
            url="https://terabyte.example/new/42",
            condition=Condition.REFURBISHED,
            limit=None,
        )
    )

    assert updated.listing_id == first.listing_id
    assert updated.seller == Seller("terabyte", "Terabyte Shop", "4.9")
    assert (updated.title, updated.url) == ("Ryzen 5 7600", "https://terabyte.example/new/42")
    assert (updated.condition, updated.per_customer_limit) == (Condition.REFURBISHED, None)
    assert first.title == "Ryzen"


def test_a_code_missing_from_a_later_page_keeps_its_last_value() -> None:
    updated = Listing.first_seen(observed()).updated_from(observed(identifiers=ListingIdentifiers(gtin="789")))

    assert updated.identifiers == ListingIdentifiers("789", "AMD", "7600", "100-100001015BOX")


def test_closing_and_reopening_keeps_the_listing_and_its_product() -> None:
    first = Listing(
        listing_id=Listing.first_seen(observed()).listing_id,
        source_id=TERABYTE,
        external_id="42",
        seller=Seller("terabyte", "Terabyte"),
        url="https://terabyte.example/42",
        title="Ryzen",
        condition=Condition.NEW,
        product_id="ryzen-5-7600",
    )

    closed = first.closed(NOW)
    reopened = closed.updated_from(observed())

    assert not closed.is_open
    assert closed.closed_at == NOW
    assert closed.closed_at is not None
    assert closed.closed_at.tzinfo is BUSINESS_TIME_ZONE
    assert first.is_open
    assert reopened.is_open
    assert (reopened.listing_id, reopened.product_id) == (first.listing_id, "ryzen-5-7600")


@pytest.mark.parametrize("other", [observed(external_id="43"), observed(seller=Seller("other", "Other"))])
def test_an_observation_of_another_listing_cannot_update_it(other: ObservedListing) -> None:
    listing = Listing.first_seen(observed())

    with pytest.raises(ValueError, match="cannot be updated"):
        listing.updated_from(other)


def test_a_listing_cannot_be_closed_at_a_naive_time() -> None:
    listing = Listing.first_seen(observed())

    with pytest.raises(ValueError, match="naive"):
        listing.closed(datetime(2026, 12, 27, 8, 0))


@pytest.mark.parametrize("closed_at", [None, NOW])
def test_linking_changes_only_the_product(closed_at: datetime | None) -> None:
    listing = dataclasses.replace(Listing.first_seen(observed()), closed_at=closed_at)

    linked = listing.linked_to("p1")

    assert linked.product_id == "p1"
    assert dataclasses.replace(linked, product_id=None) == listing
    assert linked.linked_to("p2").product_id == "p2"
    assert linked.linked_to(None) == listing


def test_the_link_survives_an_update_with_other_codes() -> None:
    linked = Listing.first_seen(observed()).linked_to("p1")

    assert linked.updated_from(observed(identifiers=ListingIdentifiers(gtin="789"))).product_id == "p1"
