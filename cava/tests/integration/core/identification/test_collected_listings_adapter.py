import dataclasses
import uuid
from datetime import datetime
from pathlib import Path

import pytest

from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.domain.collection_run import CollectionRun
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, Seller
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.persistence.sqlite_collection_run_repository import (
    SqliteCollectionRunRepository,
)
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.identification.application.ports.collected_listings import CollectedListing
from cava.core.identification.domain.product import ProductId
from cava.core.identification.infrastructure.collected_listings_adapter import CollectedListingsAdapter
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money

NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)


class Database:
    def __init__(self, file: Path) -> None:
        engine = create_database_engine(file)
        upgrade_database(engine)
        self.listings = SqliteListingRepository(engine)
        self.runs = SqliteCollectionRunRepository(engine)
        self.adapter = CollectedListingsAdapter(self.listings)

    def stored(self, source: str, *, closed_at: datetime | None = None) -> tuple[Listing, PriceSnapshot]:
        """A listing with every detail and one snapshot."""
        listing = Listing(
            ListingId.new(),
            SourceId(source),
            "42",
            Seller("77", "Peças do Zé", "98%"),
            "https://shop.example/42",
            "Ryzen 5 7600",
            Condition.USED,
            per_customer_limit=2,
            identifiers=ListingIdentifiers("730143314442", "AMD", "7600", "100-1"),
            closed_at=closed_at,
        )
        run = CollectionRun.start(listing.source_id, NOW)
        self.runs.add(run)
        snapshot = PriceSnapshot(listing.listing_id, run.run_id, Money.of("10.00"), Money.of("9.00"), 5, NOW)
        self.listings.record(listing, snapshot)
        return listing, snapshot


@pytest.fixture
def database(tmp_path: Path) -> Database:
    return Database(tmp_path / "cava.db")


def test_a_listing_is_seen_with_its_texts_and_codes_as_the_page_shows_them(database: Database) -> None:
    listing, _ = database.stored("kabum")
    listing_id = listing.listing_id.value

    assert database.adapter.get(listing_id) == CollectedListing(
        listing_id,
        gtin="730143314442",
        brand="AMD",
        model="7600",
        mpn="100-1",
        product_id=None,
        title="Ryzen 5 7600",
        url="https://shop.example/42",
        source="kabum",
    )
    assert database.adapter.get(uuid.uuid7()) is None


def test_the_condition_is_out_of_reach() -> None:
    assert {field.name for field in dataclasses.fields(CollectedListing)} == {
        "listing_id",
        "gtin",
        "brand",
        "model",
        "mpn",
        "product_id",
        "title",
        "url",
        "source",
    }


def test_the_open_listings_of_every_source_are_seen(database: Database) -> None:
    kabum, _ = database.stored("kabum")
    closed, _ = database.stored("pichau", closed_at=NOW)
    terabyte, _ = database.stored("terabyte")

    seen = [listing.listing_id for listing in database.adapter.open_listings()]

    assert seen == [kabum.listing_id.value, terabyte.listing_id.value]
    assert database.adapter.get(closed.listing_id.value) is not None


@pytest.mark.parametrize("closed_at", [None, NOW])
def test_linking_and_unlinking_change_nothing_else(database: Database, closed_at: datetime | None) -> None:
    listing, snapshot = database.stored("kabum", closed_at=closed_at)
    other, _ = database.stored("terabyte")
    listing_id, product_id = listing.listing_id.value, ProductId.new()

    database.adapter.link(listing_id, product_id)

    assert database.listings.get(listing.listing_id) == dataclasses.replace(listing, product_id=str(product_id.value))
    seen = database.adapter.get(listing_id)
    assert seen is not None
    assert seen.product_id == product_id
    assert database.listings.snapshots_of(listing.listing_id) == (snapshot,)

    database.adapter.link(listing_id, None)

    assert database.listings.get(listing.listing_id) == listing
    assert database.listings.snapshots_of(listing.listing_id) == (snapshot,)
    assert database.listings.get(other.listing_id) == other


def test_an_unknown_listing_cannot_be_linked(database: Database) -> None:
    with pytest.raises(ValueError, match="does not exist"):
        database.adapter.link(uuid.uuid7(), ProductId.new())
