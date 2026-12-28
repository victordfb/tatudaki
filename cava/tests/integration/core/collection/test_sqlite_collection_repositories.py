import dataclasses
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError

from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.domain.collection_run import CollectionRun, CollectionRunId
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, Seller
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import SourceId
from cava.core.collection.domain.source_health import SourceHealth
from cava.core.collection.infrastructure.persistence.sqlite_collection_run_repository import (
    SqliteCollectionRunRepository,
)
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.collection.infrastructure.persistence.sqlite_source_health_repository import (
    SqliteSourceHealthRepository,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money

KABUM, TERABYTE = SourceId("kabum"), SourceId("terabyte")
NOW = datetime(2026, 12, 27, 8, 0, 30, 123456, tzinfo=BUSINESS_TIME_ZONE)


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return engine


@pytest.fixture
def listings(engine: Engine) -> SqliteListingRepository:
    return SqliteListingRepository(engine)


@pytest.fixture
def runs(engine: Engine) -> SqliteCollectionRunRepository:
    return SqliteCollectionRunRepository(engine)


def a_listing(external_id: str = "42", source_id: SourceId = TERABYTE, seller: Seller | None = None) -> Listing:
    return Listing(
        listing_id=ListingId.new(),
        source_id=source_id,
        external_id=external_id,
        seller=seller or Seller("terabyte", "Terabyte"),
        url=f"https://shop.example/{external_id}",
        title="Ryzen 5 7600",
        condition=Condition.NEW,
    )


def a_run(runs: SqliteCollectionRunRepository, at: datetime = NOW) -> CollectionRunId:
    run = CollectionRun.start(TERABYTE, at)
    runs.add(run)
    return run.run_id


def a_snapshot(listing: Listing, run_id: CollectionRunId, seen_at: datetime = NOW) -> PriceSnapshot:
    return PriceSnapshot(listing.listing_id, run_id, Money.of("1099.90"), Money.of("989.91"), 5, seen_at)


def test_a_listing_with_every_detail_is_read_back_unchanged(
    listings: SqliteListingRepository, runs: SqliteCollectionRunRepository
) -> None:
    listing = dataclasses.replace(
        a_listing(seller=Seller("77", "Peças do Zé", "98% positivas")),
        condition=Condition.REFURBISHED,
        per_customer_limit=2,
        identifiers=ListingIdentifiers("0730143314442", "AMD", "7600", "100-100001015BOX"),
        product_id="ryzen-5-7600",
        closed_at=NOW,
    )
    snapshot = dataclasses.replace(a_snapshot(listing, a_run(runs)), suspect=True)

    listings.record(listing, snapshot)

    assert listings.find(listing.key) == listing
    assert listings.snapshots_of(listing.listing_id) == (snapshot,)


def test_a_listing_and_a_snapshot_with_nothing_optional_are_read_back_unchanged(
    listings: SqliteListingRepository, runs: SqliteCollectionRunRepository
) -> None:
    listing = a_listing()
    snapshot = PriceSnapshot(listing.listing_id, a_run(runs), None, None, 0, NOW)
    only_pix = PriceSnapshot(listing.listing_id, a_run(runs), None, Money.of("10.00"), None, NOW + timedelta(hours=1))

    listings.record(listing, snapshot)
    listings.record(listing, only_pix)

    assert listings.find(listing.key) == listing
    loaded = listings.snapshots_of(listing.listing_id)
    assert loaded == (snapshot, only_pix)
    assert loaded[0].seen_at.tzinfo is BUSINESS_TIME_ZONE
    assert loaded[0].suspect is False


def test_an_unknown_listing_is_not_found(listings: SqliteListingRepository) -> None:
    listing = a_listing()

    assert listings.find(listing.key) is None
    assert listings.snapshots_of(listing.listing_id) == ()


def test_runs_are_read_back_in_every_state(runs: SqliteCollectionRunRepository) -> None:
    running = CollectionRun.start(KABUM, NOW)
    completed = CollectionRun.start(KABUM, NOW).read_succeeded().finish(NOW + timedelta(minutes=1))
    failure = ConnectorFailure(FailureKind.TIMEOUT, "slow page")
    failed = CollectionRun.start(TERABYTE, NOW).read_failed(failure).finish(NOW + timedelta(minutes=2))
    for run in (running, completed, failed):
        runs.add(run)

    assert [runs.get(run.run_id) for run in (running, completed, failed)] == [running, completed, failed]
    assert runs.get(CollectionRunId.new()) is None


def test_saving_a_run_replaces_its_state(runs: SqliteCollectionRunRepository) -> None:
    run = CollectionRun.start(KABUM, NOW)
    runs.add(run)
    finished = run.finish(NOW + timedelta(minutes=1))

    runs.save(finished)

    assert runs.get(run.run_id) == finished


def test_a_run_never_added_cannot_be_saved(runs: SqliteCollectionRunRepository) -> None:
    with pytest.raises(ValueError, match="never added"):
        runs.save(CollectionRun.start(KABUM, NOW))


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE price_snapshots SET card_price = '1.00'",
        "UPDATE price_snapshots SET suspect = 1",
        "DELETE FROM price_snapshots",
        "INSERT OR REPLACE INTO price_snapshots SELECT * FROM price_snapshots",
        "REPLACE INTO price_snapshots (listing_id, run_id, card_price, seen_at, suspect) "
        "SELECT listing_id, run_id, '1.00', seen_at, suspect FROM price_snapshots",
    ],
)
def test_sql_cannot_change_delete_or_replace_a_snapshot(
    statement: str, engine: Engine, listings: SqliteListingRepository, runs: SqliteCollectionRunRepository
) -> None:
    listing = a_listing()
    snapshot = a_snapshot(listing, a_run(runs))
    listings.record(listing, snapshot)

    with pytest.raises(IntegrityError, match="append-only"), engine.begin() as connection:
        connection.execute(text(statement))

    assert listings.snapshots_of(listing.listing_id) == (snapshot,)


@pytest.mark.parametrize("table", ["listings", "collection_runs"])
def test_history_cannot_vanish_with_its_listing_or_run(
    table: str, engine: Engine, listings: SqliteListingRepository, runs: SqliteCollectionRunRepository
) -> None:
    listing = a_listing()
    listings.record(listing, a_snapshot(listing, a_run(runs)))

    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text(f"DELETE FROM {table}"))

    assert len(listings.snapshots_of(listing.listing_id)) == 1


def test_two_listings_cannot_share_source_seller_and_external_id(listings: SqliteListingRepository) -> None:
    listings.save(a_listing())

    with pytest.raises(IntegrityError):
        listings.save(a_listing())

    listings.save(a_listing(seller=Seller("other", "Other")))
    listings.save(a_listing(source_id=KABUM))


def test_a_second_snapshot_in_one_run_is_refused_and_stores_nothing(
    listings: SqliteListingRepository, runs: SqliteCollectionRunRepository
) -> None:
    listing, run_id = a_listing(), a_run(runs)
    snapshot = a_snapshot(listing, run_id)
    listings.record(listing, snapshot)
    changed = dataclasses.replace(listing, title="Changed", seller=Seller("terabyte", "Renamed"))

    with pytest.raises(IntegrityError):
        listings.record(changed, a_snapshot(listing, run_id, NOW + timedelta(hours=1)))

    assert listings.find(listing.key) == listing
    assert listings.snapshots_of(listing.listing_id) == (snapshot,)


def test_a_snapshot_of_another_listing_is_refused(
    listings: SqliteListingRepository, runs: SqliteCollectionRunRepository
) -> None:
    with pytest.raises(ValueError, match="belongs to"):
        listings.record(a_listing(), a_snapshot(a_listing("43"), a_run(runs)))


def test_closing_a_listing_keeps_its_37_snapshots_unchanged(
    listings: SqliteListingRepository, runs: SqliteCollectionRunRepository
) -> None:
    listing = a_listing()
    first = NOW - timedelta(days=37)
    snapshots = tuple(a_snapshot(listing, a_run(runs), first + timedelta(days=day)) for day in range(37))
    for snapshot in reversed(snapshots):
        listings.record(listing, snapshot)

    listings.save(listing.closed(NOW))

    assert listings.open_listings_of(TERABYTE) == ()
    assert listings.find(listing.key) == listing.closed(NOW)
    assert listings.snapshots_of(listing.listing_id) == snapshots


def test_open_listings_are_those_of_the_source_oldest_first(listings: SqliteListingRepository) -> None:
    first, second, closed = a_listing("1"), a_listing("2"), a_listing("3").closed(NOW)
    for listing in (second, closed, first, a_listing("4", KABUM)):
        listings.save(listing)

    assert listings.open_listings_of(TERABYTE) == (first, second)


def test_the_open_listings_of_every_source_come_oldest_first(listings: SqliteListingRepository) -> None:
    first, second, third = a_listing("1"), a_listing("2", KABUM), a_listing("3")
    for listing in (third, a_listing("4").closed(NOW), second, a_listing("5", KABUM).closed(NOW), first):
        listings.save(listing)

    assert listings.open_listings() == (first, second, third)


def test_without_listings_none_is_open(listings: SqliteListingRepository) -> None:
    assert listings.open_listings() == ()


def test_a_listing_is_found_by_id_open_or_closed(listings: SqliteListingRepository) -> None:
    one, closed = a_listing("1", seller=Seller("77", "Peças do Zé", "98% positivas")), a_listing("2").closed(NOW)
    listings.save(one)
    listings.save(closed)

    assert listings.get(one.listing_id) == one
    assert listings.get(closed.listing_id) == closed
    assert listings.get(ListingId.new()) is None


def test_the_latest_public_seller_data_is_shared_by_its_listings(
    listings: SqliteListingRepository, runs: SqliteCollectionRunRepository
) -> None:
    one, two = a_listing("1"), a_listing("2")
    listings.save(one)
    listings.save(two)
    renamed = Seller("terabyte", "Terabyte Shop", "4.9")

    listings.record(dataclasses.replace(one, seller=renamed), a_snapshot(one, a_run(runs)))
    listings.save(two.closed(NOW))

    loaded = listings.find(two.key)
    assert loaded is not None
    assert loaded.seller == renamed


def test_the_sellers_table_holds_only_public_data(engine: Engine) -> None:
    # BR-COL-13: a new column here is a privacy decision, so it must break this test.
    columns = {column["name"] for column in inspect(engine).get_columns("sellers")}

    assert columns == {"source_id", "external_id", "public_name", "reputation"}


def test_money_and_instants_are_stored_as_text(
    engine: Engine, listings: SqliteListingRepository, runs: SqliteCollectionRunRepository
) -> None:
    listing = a_listing()
    listings.record(listing, a_snapshot(listing, a_run(runs), datetime(2026, 12, 27, 11, 0, tzinfo=UTC)))

    with engine.connect() as connection:
        row = connection.execute(text("SELECT card_price, pix_price, seen_at FROM price_snapshots")).one()

    assert tuple(row) == ("1099.90", "989.91", "2026-12-27T11:00:00+00:00")


# The base of the suspect price rule


def test_a_listing_without_snapshots_has_no_valid_one(listings: SqliteListingRepository) -> None:
    assert listings.last_valid_snapshot_of(ListingId.new()) is None


def test_the_last_valid_snapshot_is_the_newest_with_a_price_that_is_not_suspect(
    listings: SqliteListingRepository, runs: SqliteCollectionRunRepository
) -> None:
    listing, other = a_listing("1"), a_listing("2")
    hours = [NOW + timedelta(hours=hour) for hour in range(5)]
    old = a_snapshot(listing, a_run(runs), hours[0])
    only_pix = PriceSnapshot(listing.listing_id, a_run(runs), None, Money.of("980.00"), 0, hours[1])
    suspect = dataclasses.replace(a_snapshot(listing, a_run(runs), hours[2]), suspect=True)
    without_price = PriceSnapshot(listing.listing_id, a_run(runs), None, None, 0, hours[3])
    listings.record(other, a_snapshot(other, a_run(runs), hours[4]))

    listings.record(listing, suspect)
    listings.record(listing, without_price)
    assert listings.last_valid_snapshot_of(listing.listing_id) is None

    listings.record(listing, only_pix)
    listings.record(listing, old)
    assert listings.last_valid_snapshot_of(listing.listing_id) == only_pix


def test_a_valid_snapshot_with_only_a_card_price_counts(
    listings: SqliteListingRepository, runs: SqliteCollectionRunRepository
) -> None:
    listing = a_listing()
    only_card = PriceSnapshot(listing.listing_id, a_run(runs), Money.of("980.00"), None, None, NOW)
    listings.record(listing, only_card)

    assert listings.last_valid_snapshot_of(listing.listing_id) == only_card


# What planning reads


def test_the_open_listings_of_the_given_products_come_oldest_first(listings: SqliteListingRepository) -> None:
    first, second = a_listing("1").linked_to("a"), a_listing("2", KABUM).linked_to("b")
    third = a_listing("3", seller=Seller("77", "Peças do Zé", "98% positivas")).linked_to("a")
    closed, unlinked = a_listing("4").linked_to("a").closed(NOW), a_listing("5")
    for listing in (third, closed, unlinked, second, first):
        listings.save(listing)

    assert listings.open_listings_linked_to({"a"}) == (first, third)
    assert listings.open_listings_linked_to({"a", "b", "c"}) == (first, second, third)
    assert listings.open_listings_linked_to({"A"}) == ()
    assert listings.open_listings_linked_to(set()) == ()


def test_the_newest_trusted_snapshot_of_each_listing_is_not_suspect_and_may_have_no_price(
    listings: SqliteListingRepository, runs: SqliteCollectionRunRepository
) -> None:
    sold_out, priced, only_suspect, never_seen, not_asked_for = (a_listing(number) for number in "12345")
    listings.save(never_seen)
    later = NOW + timedelta(hours=1)
    without_price = PriceSnapshot(sold_out.listing_id, a_run(runs), None, None, 0, later)
    full = a_snapshot(priced, a_run(runs))
    listings.record(sold_out, without_price)
    listings.record(sold_out, a_snapshot(sold_out, a_run(runs)))
    listings.record(priced, full)
    listings.record(priced, a_snapshot(priced, a_run(runs), NOW - timedelta(hours=1)))
    listings.record(not_asked_for, a_snapshot(not_asked_for, a_run(runs)))
    for listing in (priced, only_suspect):
        for hours in (1, 2):
            suspect = a_snapshot(listing, a_run(runs), NOW + timedelta(hours=hours))
            listings.record(listing, dataclasses.replace(suspect, suspect=True))

    asked_for = {each.listing_id for each in (sold_out, priced, only_suspect, never_seen)}

    assert listings.newest_trusted_snapshots_of(asked_for) == {
        sold_out.listing_id: without_price,
        priced.listing_id: full,
    }
    assert listings.newest_trusted_snapshots_of(set()) == {}


@pytest.mark.parametrize("first_stored", [0, 1])
def test_snapshots_of_the_same_instant_are_settled_by_run_id(
    listings: SqliteListingRepository, runs: SqliteCollectionRunRepository, first_stored: int
) -> None:
    listing = a_listing()
    earlier_run, later_run = sorted((a_run(runs), a_run(runs)), key=lambda run_id: run_id.value)
    tied = [a_snapshot(listing, earlier_run), a_snapshot(listing, later_run)]
    for snapshot in (tied[first_stored], tied[1 - first_stored]):
        listings.record(listing, snapshot)

    assert listings.newest_trusted_snapshots_of({listing.listing_id}) == {listing.listing_id: tied[1]}
    assert listings.last_valid_snapshot_of(listing.listing_id) == tied[1]


def test_the_newest_snapshot_is_found_within_one_second(
    listings: SqliteListingRepository, runs: SqliteCollectionRunRepository
) -> None:
    listing, whole_second = a_listing(), NOW.replace(microsecond=0)
    newer_run, older_run = a_run(runs), a_run(runs)
    newer = a_snapshot(listing, newer_run, whole_second + timedelta(microseconds=1))
    listings.record(listing, newer)
    listings.record(listing, a_snapshot(listing, older_run, whole_second))

    assert listings.newest_trusted_snapshots_of({listing.listing_id}) == {listing.listing_id: newer}
    assert listings.last_valid_snapshot_of(listing.listing_id) == newer


# Source health


def health_after(
    runs: SqliteCollectionRunRepository,
    source_id: SourceId,
    results: int,
    kind: FailureKind | None = None,
    previous: SourceHealth | None = None,
) -> SourceHealth:
    """The health after a stored run that was read well, or that failed with `kind`."""
    run = CollectionRun.start(source_id, NOW)
    read = run.read_succeeded() if kind is None else run.read_failed(ConnectorFailure(kind, "why"))
    finished = read.finish(NOW + timedelta(minutes=5))
    runs.add(finished)
    health = SourceHealth.after(finished, results, previous)
    assert health is not None
    return health


def test_health_survives_closing_and_reopening_the_database(tmp_path: Path) -> None:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    runs = SqliteCollectionRunRepository(engine)
    healthy = health_after(runs, SourceId("pichau"), 48)
    failing = health_after(runs, KABUM, 0, FailureKind.TIMEOUT)
    was_healthy = health_after(runs, TERABYTE, 48)
    blocked = health_after(runs, TERABYTE, 2, FailureKind.HUMAN_CHECK, was_healthy)
    for health in (healthy, blocked, failing):
        SqliteSourceHealthRepository(engine).save(health)
    engine.dispose()

    reopened = create_database_engine(tmp_path / "cava.db")
    upgrade_database(reopened)
    stored = SqliteSourceHealthRepository(reopened)

    assert stored.list_all() == (failing, healthy, blocked)
    assert [stored.get(health.source_id) for health in (healthy, failing, blocked)] == [healthy, failing, blocked]
    loaded = stored.get(TERABYTE)
    assert loaded is not None
    assert loaded.since.tzinfo is BUSINESS_TIME_ZONE
    assert loaded.offers_are_stale is False


def test_saving_the_health_of_a_source_replaces_every_field(
    engine: Engine, runs: SqliteCollectionRunRepository
) -> None:
    stored = SqliteSourceHealthRepository(engine)
    healthy, failing = health_after(runs, KABUM, 48), health_after(runs, KABUM, 0, FailureKind.TIMEOUT)

    for health in (healthy, failing, healthy):  # back and forth, so that empty fields replace full ones too
        stored.save(health)
        assert stored.list_all() == (health,)


def test_a_source_without_health_is_not_found(engine: Engine) -> None:
    stored = SqliteSourceHealthRepository(engine)

    assert stored.get(KABUM) is None
    assert stored.list_all() == ()


def test_health_needs_a_stored_run(engine: Engine) -> None:
    run = CollectionRun.start(KABUM, NOW).read_succeeded().finish(NOW)
    health = SourceHealth.after(run, 1, None)
    assert health is not None

    with pytest.raises(IntegrityError):
        SqliteSourceHealthRepository(engine).save(health)


def test_a_run_ended_by_a_human_check_is_read_back(runs: SqliteCollectionRunRepository) -> None:
    failure = ConnectorFailure(FailureKind.HUMAN_CHECK, "asked for a human check")
    run = CollectionRun.start(KABUM, NOW).read_failed(failure).finish(NOW)
    runs.add(run)

    loaded = runs.get(run.run_id)

    assert loaded == run
    assert loaded is not None
    assert loaded.met_human_check
