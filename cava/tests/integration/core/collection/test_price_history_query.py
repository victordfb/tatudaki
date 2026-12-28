"""One contract for `price_points_linked_to` of the in-memory and the SQLite listing repository, and the query."""

import dataclasses
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.application.handlers.list_price_history_handler import ListPriceHistoryHandler
from cava.core.collection.application.ports.listing_repository import ListingRepository
from cava.core.collection.application.queries.list_price_history import ListPriceHistory, PricePointView
from cava.core.collection.domain.collection_run import CollectionRun, CollectionRunId
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.price_point import PricePoint
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.in_memory import InMemoryListingRepository
from cava.core.collection.infrastructure.persistence.sqlite_collection_run_repository import (
    SqliteCollectionRunRepository,
)
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok
from tests.monitoring_world import sao_paulo

KABUM, PICHAU = SourceId("kabum"), SourceId("pichau")
RTX, OTHER = "rtx-5070", "ryzen-5-7600"
SINCE, BEFORE = sao_paulo(1, 8), sao_paulo(28, 8)


class Store:
    """A listing repository with a way to record snapshots, whichever the implementation."""

    def __init__(self, repository: ListingRepository, new_run: Callable[[SourceId, datetime], CollectionRunId]) -> None:
        self.repository = repository
        self._new_run = new_run
        self._count = 0

    def listing(
        self,
        product: str | None = RTX,
        source: SourceId = KABUM,
        condition: Condition = Condition.NEW,
        closed_at: datetime | None = None,
    ) -> Listing:
        self._count += 1
        return Listing(
            listing_id=ListingId.new(),
            source_id=source,
            external_id=str(self._count),
            seller=Seller(source.value, source.value.title()),
            url=f"https://{source.value}.example/{self._count}",
            title="Item",
            condition=condition,
            product_id=product,
            closed_at=closed_at,
        )

    def see(
        self,
        listing: Listing,
        at: datetime,
        card: str | None = "100.00",
        pix: str | None = None,
        stock: int | None = None,
        suspect: bool = False,
    ) -> None:
        run_id = self._new_run(listing.source_id, at)
        snapshot = PriceSnapshot(
            listing.listing_id,
            run_id,
            None if card is None else Money.of(card),
            None if pix is None else Money.of(pix),
            stock,
            at,
            suspect,
        )
        self.repository.record(listing, snapshot)

    def points(self, *products: str, since: datetime = SINCE, before: datetime = BEFORE) -> tuple[PricePoint, ...]:
        return self.repository.price_points_linked_to(set(products), since, before)

    def prices(self, *products: str, since: datetime = SINCE, before: datetime = BEFORE) -> list[str]:
        return [str(point.price.amount) for point in self.points(*products, since=since, before=before)]


def in_memory(_: Path) -> Store:
    return Store(InMemoryListingRepository(), lambda source, at: CollectionRunId.new())


def sqlite(folder: Path) -> Store:
    engine = create_database_engine(folder / "cava.db")
    upgrade_database(engine)
    runs = SqliteCollectionRunRepository(engine)

    def new_run(source: SourceId, at: datetime) -> CollectionRunId:
        run = CollectionRun.start(source, at)
        runs.add(run)
        return run.run_id

    return Store(SqliteListingRepository(engine), new_run)


@pytest.fixture(params=[in_memory, sqlite], ids=["in-memory", "sqlite"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Store:
    factory: Callable[[Path], Store] = request.param
    return factory(tmp_path)


def test_a_trusted_priced_price_of_a_new_linked_listing_is_a_point(store: Store) -> None:
    listing = store.listing()
    store.see(listing, sao_paulo(10, 9), card="3500.00")

    assert store.points(RTX) == (PricePoint(RTX, KABUM, sao_paulo(10, 9), Money.of("3500.00")),)


def test_the_price_is_the_lower_of_the_card_and_the_pix_price(store: Store) -> None:
    listing = store.listing()
    store.see(listing, sao_paulo(10, 9), card="3500.00", pix="3300.00")
    store.see(listing, sao_paulo(11, 9), card="3200.00", pix="3300.00")
    store.see(listing, sao_paulo(12, 9), card=None, pix="3100.00")
    store.see(listing, sao_paulo(13, 9), card="3000.00", pix=None)

    assert store.prices(RTX) == ["3300.00", "3200.00", "3100.00", "3000.00"]


def test_a_suspect_snapshot_is_not_history(store: Store) -> None:
    store.see(store.listing(), sao_paulo(10, 9), suspect=True)

    assert store.points(RTX) == ()


def test_a_snapshot_without_a_price_is_not_history(store: Store) -> None:
    store.see(
        store.listing(), sao_paulo(10, 9), card=None, pix=None, stock=0
    )  # a snapshot without a price can only be out of stock

    assert store.points(RTX) == ()


def test_an_out_of_stock_snapshot_is_not_history_but_unknown_and_positive_stock_are(store: Store) -> None:
    listing = store.listing()
    store.see(listing, sao_paulo(10, 9), card="10.00", stock=0)
    store.see(listing, sao_paulo(11, 9), card="11.00", stock=None)
    store.see(listing, sao_paulo(12, 9), card="12.00", stock=1)

    assert store.prices(RTX) == ["11.00", "12.00"]


@pytest.mark.parametrize("condition", [Condition.USED, Condition.REFURBISHED, Condition.UNKNOWN])
def test_a_listing_that_is_not_new_is_not_history(store: Store, condition: Condition) -> None:
    store.see(store.listing(condition=condition), sao_paulo(10, 9))

    assert store.points(RTX) == ()


def test_a_closed_listing_still_counts(store: Store) -> None:
    store.see(store.listing(closed_at=sao_paulo(20, 9)), sao_paulo(10, 9), card="42.00")

    assert store.prices(RTX) == ["42.00"]


def test_only_listings_linked_to_the_asked_products_count(store: Store) -> None:
    store.see(store.listing(RTX), sao_paulo(10, 9), card="1.00")
    store.see(store.listing(OTHER), sao_paulo(10, 10), card="2.00")
    store.see(store.listing(None), sao_paulo(10, 11), card="3.00")

    assert store.prices(RTX) == ["1.00"]
    assert store.prices(OTHER) == ["2.00"]
    assert store.prices(RTX, OTHER) == ["1.00", "2.00"]
    assert store.prices("unknown") == []


def test_no_products_means_no_points(store: Store) -> None:
    store.see(store.listing(), sao_paulo(10, 9))

    assert store.points() == ()


def test_the_window_includes_since_and_excludes_before(store: Store) -> None:
    listing = store.listing()
    store.see(listing, SINCE - timedelta(microseconds=1), card="1.00")
    store.see(listing, SINCE, card="2.00")
    store.see(listing, BEFORE - timedelta(microseconds=1), card="3.00")
    store.see(listing, BEFORE, card="4.00")

    assert store.prices(RTX) == ["2.00", "3.00"]


def test_the_window_edges_are_instants_not_wall_clock_texts(store: Store) -> None:
    listing = store.listing()
    utc_edge = SINCE.astimezone(UTC)
    store.see(listing, SINCE, card="2.00")

    assert store.prices(RTX, since=utc_edge) == ["2.00"]


def test_points_come_oldest_first_across_sources_and_listings(store: Store) -> None:
    store.see(store.listing(source=PICHAU), sao_paulo(12, 9), card="3.00")
    store.see(store.listing(source=KABUM), sao_paulo(10, 9), card="1.00")
    store.see(store.listing(source=KABUM), sao_paulo(11, 9), card="2.00")

    points = store.points(RTX)

    assert [(point.seen_at.day, point.source_id) for point in points] == [(10, KABUM), (11, KABUM), (12, PICHAU)]


def test_the_points_carry_aware_business_time_instants(store: Store) -> None:
    store.see(store.listing(), sao_paulo(10, 9))

    [point] = store.points(RTX)

    assert point.seen_at.tzinfo is BUSINESS_TIME_ZONE
    assert point.seen_at == sao_paulo(10, 9)


def test_the_query_maps_points_to_views_and_an_empty_product_set_asks_nothing(store: Store) -> None:
    store.see(store.listing(source=PICHAU), sao_paulo(10, 9), card="3500.00")
    handler = ListPriceHistoryHandler(store.repository)

    result = handler.handle(ListPriceHistory(frozenset({RTX}), SINCE, BEFORE))
    empty = handler.handle(ListPriceHistory(frozenset(), SINCE, BEFORE))

    assert result == Ok((PricePointView(RTX, "pichau", sao_paulo(10, 9), Money.of("3500.00")),))
    assert empty == Ok(())


def test_a_snapshot_of_another_listing_of_the_same_product_is_counted_per_snapshot(store: Store) -> None:
    first, second = store.listing(), dataclasses.replace(store.listing(), product_id=RTX)
    store.see(first, sao_paulo(10, 9), card="5.00")
    store.see(second, sao_paulo(10, 9), card="5.00")

    assert store.prices(RTX) == ["5.00", "5.00"]
