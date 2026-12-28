import dataclasses
from datetime import UTC, datetime, timedelta

import pytest

from cava.core.collection.domain.collection_run import CollectionRun, CollectionRunId
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.domain.shipping import Cep
from cava.core.collection.domain.source import SourceId
from cava.core.collection.domain.source_health import SourceHealth
from cava.core.collection.infrastructure.in_memory import (
    FakeSourceConnector,
    InMemoryCollectionRunRepository,
    InMemoryListingRepository,
    InMemorySourceHealthRepository,
)
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

KABUM = SourceId("kabum")
NOW = datetime(2026, 12, 27, 11, 0, tzinfo=UTC)


def a_listing(external_id: str = "1") -> Listing:
    seller = Seller("kabum", "Kabum")
    return Listing(ListingId.new(), KABUM, external_id, seller, "https://kabum.example/1", "Fan", Condition.NEW)


def a_snapshot(listing: Listing, run_id: CollectionRunId, seen_at: datetime = NOW) -> PriceSnapshot:
    return PriceSnapshot(listing.listing_id, run_id, Money.of("10.00"), None, None, seen_at)


def test_runs_must_be_added_once_before_they_are_saved() -> None:
    runs, run = InMemoryCollectionRunRepository(), CollectionRun.start(KABUM, NOW)

    with pytest.raises(ValueError, match="never added"):
        runs.save(run)
    runs.add(run)
    with pytest.raises(ValueError, match="already added"):
        runs.add(run)
    runs.save(run.finish(NOW))

    assert runs.get(run.run_id) == run.finish(NOW)


def test_listings_behave_like_the_database_ones() -> None:
    listings, listing, run_id = InMemoryListingRepository(), a_listing(), CollectionRunId.new()
    later = a_snapshot(listing, CollectionRunId.new(), NOW + timedelta(hours=1))
    listings.record(listing, later)
    listings.record(listing, a_snapshot(listing, run_id))

    with pytest.raises(ValueError, match="already has a snapshot"):
        listings.record(listing, a_snapshot(listing, run_id))
    with pytest.raises(ValueError, match="belongs to"):
        listings.record(listing, a_snapshot(a_listing("2"), CollectionRunId.new()))

    assert listings.snapshots_of(listing.listing_id) == (a_snapshot(listing, run_id), later)
    listings.save(listing.closed(NOW))
    assert listings.open_listings_of(KABUM) == ()
    assert len(listings.snapshots_of(listing.listing_id)) == 2


def test_the_latest_seller_data_is_shared_by_its_listings() -> None:
    listings, one, two = InMemoryListingRepository(), a_listing("1"), a_listing("2")
    listings.save(one)
    listings.save(two)
    renamed = Seller("kabum", "KaBuM!", "4.9")

    listings.record(dataclasses.replace(one, seller=renamed), a_snapshot(one, CollectionRunId.new()))

    assert [listing.seller for listing in listings.open_listings_of(KABUM)] == [renamed, renamed]


def test_the_fake_connector_answers_its_script_and_records_its_calls() -> None:
    connector, listing = FakeSourceConnector(), a_listing()

    assert connector.search(ProductQuery("fan")) == Ok(())
    with pytest.raises(LookupError, match="no scripted answer"):
        connector.refresh(listing)

    assert connector.calls == [ProductQuery("fan"), listing.key]
    assert connector.shipping_quote((), Cep("01310100")) == Ok(None)


def test_the_last_valid_snapshot_has_a_price_and_is_not_suspect() -> None:
    listings, listing = InMemoryListingRepository(), a_listing()
    assert listings.last_valid_snapshot_of(listing.listing_id) is None
    valid = a_snapshot(listing, CollectionRunId.new())
    suspect = dataclasses.replace(a_snapshot(listing, CollectionRunId.new(), NOW + timedelta(hours=1)), suspect=True)
    no_price = PriceSnapshot(listing.listing_id, CollectionRunId.new(), None, None, 0, NOW + timedelta(hours=2))
    for snapshot in (no_price, suspect, valid):
        listings.record(listing, snapshot)

    assert listings.last_valid_snapshot_of(listing.listing_id) == valid


def test_the_health_of_a_source_is_replaced_and_listed_by_source_id() -> None:
    stored = InMemorySourceHealthRepository()
    health = {
        name: SourceHealth.after(CollectionRun.start(SourceId(name), NOW).read_succeeded().finish(NOW), 1, None)
        for name in ("terabyte", "kabum")
    }
    terabyte, kabum = health["terabyte"], health["kabum"]
    assert terabyte is not None
    assert kabum is not None
    changed = dataclasses.replace(kabum, last_run_results=2)

    for each in (terabyte, kabum, changed):
        stored.save(each)

    assert stored.get(KABUM) == changed
    assert stored.get(SourceId("pichau")) is None
    assert stored.list_all() == (changed, terabyte)


def test_listings_are_found_by_id_open_or_closed() -> None:
    listings, one, closed = InMemoryListingRepository(), a_listing("1"), a_listing("2").closed(NOW)
    listings.save(one)
    listings.save(closed)

    assert listings.get(one.listing_id) == one
    assert listings.get(closed.listing_id) == closed
    assert listings.get(ListingId.new()) is None


def test_the_open_listings_of_every_source_come_oldest_first() -> None:
    listings, first, closed = InMemoryListingRepository(), a_listing("1"), a_listing("2").closed(NOW)
    second = dataclasses.replace(a_listing("3"), source_id=SourceId("terabyte"), seller=Seller("terabyte", "Terabyte"))
    third = a_listing("4")
    for listing in (third, closed, second, first):
        listings.save(listing)

    assert listings.open_listings() == (first, second, third)
    assert listings.open_listings_of(KABUM) == (first, third)


def test_the_open_listings_of_the_given_products_come_oldest_first() -> None:
    listings = InMemoryListingRepository()
    first, second, third = (a_listing(number).linked_to(product) for number, product in zip("123", "aba", strict=True))
    closed, unlinked = a_listing("4").linked_to("a").closed(NOW), a_listing("5")
    for listing in (third, closed, unlinked, second, first):
        listings.save(listing)

    assert listings.open_listings_linked_to({"a"}) == (first, third)
    assert listings.open_listings_linked_to({"a", "b", "c"}) == (first, second, third)
    assert listings.open_listings_linked_to(set()) == ()


def test_the_newest_trusted_snapshot_of_each_listing_is_not_suspect_and_may_have_no_price() -> None:
    listings, sold_out, priced, only_suspect = (InMemoryListingRepository(), *map(a_listing, "123"))
    without_price = PriceSnapshot(sold_out.listing_id, CollectionRunId.new(), None, None, 0, NOW + timedelta(hours=1))
    listings.record(sold_out, without_price)
    listings.record(sold_out, a_snapshot(sold_out, CollectionRunId.new()))
    tied = [a_snapshot(priced, CollectionRunId.new()) for _ in range(2)]
    for snapshot in reversed(tied):
        listings.record(priced, snapshot)
    for listing in (priced, only_suspect):
        later = a_snapshot(listing, CollectionRunId.new(), NOW + timedelta(hours=1))
        listings.record(listing, dataclasses.replace(later, suspect=True))

    asked_for = {listing.listing_id for listing in (sold_out, priced, only_suspect)}

    assert listings.newest_trusted_snapshots_of(asked_for) == {
        sold_out.listing_id: without_price,
        priced.listing_id: tied[1],
    }
    assert listings.newest_trusted_snapshots_of({priced.listing_id}) == {priced.listing_id: tied[1]}
    assert listings.newest_trusted_snapshots_of(set()) == {}
