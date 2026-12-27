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
from cava.core.collection.infrastructure.persistence.sqlite_collection_run_repository import (
    SqliteCollectionRunRepository,
)
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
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
