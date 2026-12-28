import logging
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from cava.core.collection.application.commands.collect_offers import CollectOffers
from cava.core.collection.application.handlers.collect_offers_handler import CollectOffersHandler
from cava.core.collection.domain.collection_run import CollectionRun
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.connector_health import ConnectorHealth
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.domain.source_health import HealthReason, SourceHealth
from cava.core.collection.infrastructure.in_memory import (
    FakeSourceConnector,
    InMemoryCollectionRunRepository,
    InMemoryListingRepository,
    InMemorySourceConnectors,
    InMemorySourceHealthRepository,
)
from cava.core.planning.application.ports.offer_refresher import REFRESH_AFTER, OfferRefresh
from cava.core.planning.domain.values import ProductId
from cava.core.planning.infrastructure.collected_offer_refresher import CollectedOfferRefresher
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok

NOW = datetime(2026, 12, 28, 14, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM = Source(SourceId("kabum"), "Kabum")
PICHAU = Source(SourceId("pichau"), "Pichau")
TERABYTE = Source(SourceId("terabyte"), "Terabyte")
RYZEN, GPU = ProductId("ryzen"), ProductId("gpu")


class World:
    def __init__(self, *sources: Source) -> None:
        self.clock = FakeClock(NOW)
        self.fakes = {source: FakeSourceConnector() for source in sources}
        self.connectors = InMemorySourceConnectors(self.fakes)
        self.listings = InMemoryListingRepository()
        self.runs = InMemoryCollectionRunRepository()
        self.health = InMemorySourceHealthRepository()
        self.collect = CollectOffersHandler(self.connectors, self.listings, self.runs, self.health, self.clock)
        self.refresher = CollectedOfferRefresher(self.listings, self.health, self.connectors, self.collect, self.clock)

    def observed(self, source: Source, external_id: str, price: str, at: datetime) -> ObservedListing:
        return ObservedListing(
            source_id=source.source_id,
            external_id=external_id,
            seller=Seller(source.source_id.value, source.name),
            url=f"https://{source.source_id.value}.example/{external_id}",
            title=external_id,
            condition=Condition.NEW,
            card_price=Money.of(price),
            pix_price=None,
            stock=None,
            seen_at=at,
        )

    def listing(
        self,
        source: Source,
        external_id: str,
        *,
        product: ProductId | None = RYZEN,
        age: timedelta = timedelta(hours=3),
        price: str = "100.00",
        scripted: str | bool | None = True,
    ) -> Listing:
        """An open listing last seen `age` ago; the source will answer its refresh with a new price when scripted."""
        observation = self.observed(source, external_id, price, NOW - age)
        listing = Listing.first_seen(observation).linked_to(None if product is None else product.value)
        run = CollectionRun.start(source.source_id, NOW - age)
        self.listings.record(listing, PriceSnapshot.of(observation, listing.listing_id, run.run_id))
        if scripted is True:
            self.fakes[source].answer_refresh(listing.key, Ok(self.observed(source, external_id, "90.00", NOW)))
        return listing

    def block(self, source: Source) -> None:
        run = CollectionRun.start(source.source_id, NOW)
        self.health.save(
            SourceHealth(
                source.source_id,
                ConnectorHealth.BLOCKED,
                HealthReason.HUMAN_CHECK,
                False,
                NOW,
                NOW,
                run.run_id,
                0,
            )
        )

    def refresh(self, *products: ProductId) -> OfferRefresh:
        return self.refresher.refresh(frozenset(products or (RYZEN,)), REFRESH_AFTER, NOW)

    def price_of(self, listing: Listing) -> str:
        newest = self.listings.newest_trusted_snapshots_of({listing.listing_id})[listing.listing_id]
        assert newest.card_price is not None
        return str(newest.card_price.amount)


def test_a_listing_older_than_two_hours_is_read_again_and_nothing_failed() -> None:
    world = World(KABUM)
    listing = world.listing(KABUM, "k1", age=timedelta(hours=3))

    outcome = world.refresh()

    assert outcome == OfferRefresh(True, ())
    assert world.fakes[KABUM].calls == [listing.key]
    assert world.price_of(listing) == "90.00"


def test_a_listing_exactly_two_hours_old_or_younger_is_not_read_and_nothing_is_attempted() -> None:
    world = World(KABUM)
    world.listing(KABUM, "k1", age=timedelta(hours=2))
    world.listing(KABUM, "k2", age=timedelta(minutes=5))

    outcome = world.refresh()

    assert outcome == OfferRefresh(False, ())
    assert world.fakes[KABUM].calls == []
    assert world.connectors.opened == []


def test_a_listing_one_second_over_two_hours_is_stale() -> None:
    world = World(KABUM)
    world.listing(KABUM, "k1", age=timedelta(hours=2, seconds=1))

    assert world.refresh() == OfferRefresh(True, ())


def test_only_the_stale_listings_of_the_requested_products_are_read_and_only_on_their_sources() -> None:
    world = World(KABUM, PICHAU, TERABYTE)
    stale = world.listing(KABUM, "k-stale", age=timedelta(hours=5))
    world.listing(KABUM, "k-fresh", age=timedelta(minutes=30))
    other_product = world.listing(PICHAU, "p-gpu", product=GPU, age=timedelta(hours=9))
    unlinked = world.listing(TERABYTE, "t-unlinked", product=None, age=timedelta(hours=9))

    outcome = world.refresh()

    assert outcome == OfferRefresh(True, ())
    assert world.fakes[KABUM].calls == [stale.key]
    assert world.fakes[PICHAU].calls == []
    assert world.fakes[TERABYTE].calls == []
    assert world.connectors.opened == [KABUM.source_id]
    assert world.price_of(other_product) == "100.00"
    assert world.price_of(unlinked) == "100.00"


def test_no_search_is_made_and_no_listing_is_discovered() -> None:
    world = World(KABUM)
    world.listing(KABUM, "k1")
    world.fakes[KABUM].answer_search("ryzen", Ok((world.observed(KABUM, "brand-new", "1.00", NOW),)))

    world.refresh()

    assert world.listings.find(Listing.first_seen(world.observed(KABUM, "brand-new", "1.00", NOW)).key) is None


def test_the_listings_of_every_source_with_a_stale_listing_are_read_in_one_collection() -> None:
    world = World(KABUM, PICHAU)
    first = world.listing(KABUM, "k1")
    second = world.listing(PICHAU, "p1", age=timedelta(hours=4))

    outcome = world.refresh()

    assert outcome == OfferRefresh(True, ())
    assert world.fakes[KABUM].calls == [first.key]
    assert world.fakes[PICHAU].calls == [second.key]


def test_a_blocked_source_is_never_touched_and_counts_as_a_failed_refresh() -> None:
    world = World(KABUM, PICHAU)
    world.listing(KABUM, "k1")
    world.listing(PICHAU, "p1")
    world.block(PICHAU)

    outcome = world.refresh()

    assert outcome == OfferRefresh(True, ("Pichau",))
    assert world.fakes[PICHAU].calls == []
    assert world.connectors.opened == [KABUM.source_id]


def test_only_blocked_sources_make_no_collection_at_all() -> None:
    world = World(PICHAU)
    world.listing(PICHAU, "p1")
    world.block(PICHAU)

    outcome = world.refresh()

    assert outcome == OfferRefresh(True, ("Pichau",))
    assert world.connectors.opened == []


@pytest.mark.parametrize("kind", [FailureKind.TIMEOUT, FailureKind.HUMAN_CHECK])
def test_a_source_whose_read_failed_is_named_and_the_others_are_still_refreshed(kind: FailureKind) -> None:
    world = World(KABUM, PICHAU)
    broken = world.listing(KABUM, "k1", scripted=False)
    world.fakes[KABUM].answer_refresh(broken.key, Err(ConnectorFailure(kind, "boom")))
    fine = world.listing(PICHAU, "p1")

    outcome = world.refresh()

    assert outcome == OfferRefresh(True, ("Kabum",))
    assert world.price_of(fine) == "90.00"
    assert world.price_of(broken) == "100.00"


def test_a_listing_the_source_did_not_move_past_the_call_is_a_failed_refresh_even_in_a_completed_run() -> None:
    world = World(KABUM)
    listing = world.listing(KABUM, "k1", scripted=False)
    world.fakes[KABUM].answer_refresh(listing.key, Ok(world.observed(KABUM, "k1", "90.00", NOW - timedelta(hours=1))))

    assert world.refresh() == OfferRefresh(True, ("Kabum",))


def test_an_exception_of_the_connector_is_a_failed_source_and_not_an_exception() -> None:
    world = World(KABUM)
    listing = world.listing(KABUM, "k1", scripted=False)
    world.fakes[KABUM].answer_refresh(listing.key, RuntimeError("driver crashed"))

    assert world.refresh() == OfferRefresh(True, ("Kabum",))


def test_a_listing_that_is_gone_counts_as_refreshed_and_is_closed() -> None:
    world = World(KABUM)
    listing = world.listing(KABUM, "k1", scripted=False)
    world.fakes[KABUM].answer_refresh(listing.key, Ok(ListingGone()))

    outcome = world.refresh()

    assert outcome == OfferRefresh(True, ())
    stored = world.listings.get(listing.listing_id)
    assert stored is not None
    assert stored.is_open is False


def test_a_closed_listing_is_never_refreshed() -> None:
    world = World(KABUM)
    listing = world.listing(KABUM, "k1")
    world.listings.save(listing.closed(NOW - timedelta(hours=1)))

    assert world.refresh() == OfferRefresh(False, ())
    assert world.fakes[KABUM].calls == []


def test_a_source_that_is_not_registered_any_more_is_skipped_without_an_error() -> None:
    world = World(KABUM)
    world.listing(KABUM, "k1")
    removed = Source(SourceId("removed"), "Removed")
    observation = world.observed(removed, "r1", "50.00", NOW - timedelta(hours=8))
    listing = Listing.first_seen(observation).linked_to(RYZEN.value)
    world.listings.record(
        listing, PriceSnapshot.of(observation, listing.listing_id, CollectionRun.start(removed.source_id, NOW).run_id)
    )

    outcome = world.refresh()

    assert outcome == OfferRefresh(True, ())
    assert world.connectors.opened == [KABUM.source_id]


def test_a_listing_without_a_trusted_snapshot_is_skipped() -> None:
    world = World(KABUM)
    observation = world.observed(KABUM, "no-snapshot", "10.00", NOW - timedelta(hours=8))
    listing = Listing.first_seen(observation).linked_to(RYZEN.value)
    world.listings.save(listing)

    assert world.refresh() == OfferRefresh(False, ())
    assert world.fakes[KABUM].calls == []


def test_a_listing_whose_newest_snapshot_is_suspect_does_not_count_as_stale_data_to_read_twice() -> None:
    world = World(KABUM)
    listing = world.listing(KABUM, "k1", age=timedelta(minutes=10))
    observation = world.observed(KABUM, "k1", "1.00", NOW - timedelta(hours=6))
    world.listings.record(
        listing,
        replace(
            PriceSnapshot.of(observation, listing.listing_id, CollectionRun.start(KABUM.source_id, NOW).run_id),
            suspect=True,
        ),
    )

    assert world.refresh() == OfferRefresh(False, ())


def test_failed_sources_are_sorted_by_name() -> None:
    world = World(PICHAU, KABUM, TERABYTE)
    for source in (PICHAU, KABUM, TERABYTE):
        world.listing(source, f"{source.source_id.value}-1")
        world.block(source)

    assert world.refresh() == OfferRefresh(True, ("Kabum", "Pichau", "Terabyte"))


def test_an_exception_in_the_collection_is_logged_with_its_traceback_and_notes_every_source_tried(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = World(KABUM, PICHAU)
    world.listing(KABUM, "k1")
    world.listing(PICHAU, "p1")

    class Exploding(CollectOffersHandler):
        def handle(self, request: CollectOffers):  # type: ignore[no-untyped-def]
            raise RuntimeError("the page said: hunter2")

    refresher = CollectedOfferRefresher(
        world.listings,
        world.health,
        world.connectors,
        Exploding(world.connectors, world.listings, world.runs, world.health, world.clock),
        world.clock,
    )

    with caplog.at_level(logging.ERROR):
        outcome = refresher.refresh(frozenset({RYZEN}), REFRESH_AFTER, NOW)

    assert outcome == OfferRefresh(True, ("Kabum", "Pichau"))
    assert "hunter2" not in repr(outcome)
    [record] = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert isinstance(record.exc_info, tuple)
    assert record.exc_info[0] is RuntimeError
    assert "hunter2" not in record.getMessage()


def test_an_exception_before_anything_was_tried_still_returns_an_answer(caplog: pytest.LogCaptureFixture) -> None:
    world = World(KABUM)

    class Broken:
        def open_listings_linked_to(self, product_ids):
            raise OSError("disk")

    refresher = CollectedOfferRefresher(
        Broken(),  # type: ignore[arg-type]
        world.health,
        world.connectors,
        world.collect,
        world.clock,
    )

    with caplog.at_level(logging.ERROR):
        outcome = refresher.refresh(frozenset({RYZEN}), REFRESH_AFTER, NOW)

    assert outcome == OfferRefresh(True, ())


def test_a_refused_collection_request_is_a_failure_of_the_sources_it_asked_for(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = World(KABUM)
    world.listing(KABUM, "k1")
    # The listing's source is known to the refresher but the collection no longer registers it.
    world.collect = CollectOffersHandler(
        InMemorySourceConnectors({}), world.listings, world.runs, world.health, world.clock
    )
    refresher = CollectedOfferRefresher(world.listings, world.health, world.connectors, world.collect, world.clock)

    with caplog.at_level(logging.WARNING):
        outcome = refresher.refresh(frozenset({RYZEN}), REFRESH_AFTER, NOW)

    assert outcome == OfferRefresh(True, ("Kabum",))


def test_the_collection_command_does_not_count_failures_as_source_health() -> None:
    world = World(KABUM)
    world.listing(KABUM, "k1")
    requests: list[CollectOffers] = []

    class Recording(CollectOffersHandler):
        def handle(self, request: CollectOffers):  # type: ignore[no-untyped-def]
            requests.append(request)
            return super().handle(request)

    refresher = CollectedOfferRefresher(
        world.listings,
        world.health,
        world.connectors,
        Recording(world.connectors, world.listings, world.runs, world.health, world.clock),
        world.clock,
    )

    refresher.refresh(frozenset({RYZEN}), REFRESH_AFTER, NOW)

    [request] = requests
    assert request.failures_count_as_health is False


def test_a_failed_refresh_leaves_the_health_of_the_source_unchanged() -> None:
    world = World(KABUM)
    broken = world.listing(KABUM, "k1", scripted=False)
    world.fakes[KABUM].answer_refresh(broken.key, Err(ConnectorFailure(FailureKind.TIMEOUT, "slow")))

    assert world.refresh() == OfferRefresh(True, ("Kabum",))

    assert world.health.get(KABUM.source_id) is None
