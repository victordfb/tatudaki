from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import Engine, text

from cava.app.composition_root import build_collected_offer_catalog, build_mediator
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.domain.collection_run import CollectionRun
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.domain.source_health import SourceHealth
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector, InMemorySourceConnectors
from cava.core.collection.infrastructure.persistence.sqlite_collection_run_repository import (
    SqliteCollectionRunRepository,
)
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.collection.infrastructure.persistence.sqlite_source_health_repository import (
    SqliteSourceHealthRepository,
)
from cava.core.identification.domain.match_decision import MatchBasis
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.identification.domain.review_item import JudgedCodes, ReviewCandidate, ReviewItem
from cava.core.identification.infrastructure.persistence.sqlite_product_repository import SqliteProductRepository
from cava.core.identification.infrastructure.persistence.sqlite_review_item_repository import (
    SqliteReviewItemRepository,
)
from cava.core.planning.application.queries.coverage_report import CoverageReport, CoverageReportView
from cava.core.planning.application.queries.read_shopping_list import UnreadableShoppingList
from cava.core.planning.infrastructure.in_memory import InMemoryCashbackCatalog, InMemoryCouponCatalog
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import Mediator, NoHandlerRegistered
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result

NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
SOURCES = (
    Source(SourceId("kabum"), "Kabum"),
    Source(SourceId("pichau"), "Pichau"),
    Source(SourceId("terabyte"), "Terabyte"),
    Source(SourceId("mercado-livre"), "Mercado Livre"),
)
HEADER = "qty;EAN;MPN;brand;model;alternatives;used_allowed\n"


class CoverageWorld:
    """Real repositories over a migrated SQLite file, the real mediator, four registered sources."""

    def __init__(self, database_file: Path, sources: tuple[Source, ...] = SOURCES) -> None:
        self.engine: Engine = create_database_engine(database_file)
        upgrade_database(self.engine)
        self.sources = sources
        self.clock = FakeClock(NOW)
        self.products = SqliteProductRepository(self.engine)
        self.listings = SqliteListingRepository(self.engine)
        self.runs = SqliteCollectionRunRepository(self.engine)
        self.health = SqliteSourceHealthRepository(self.engine)
        self.review_items = SqliteReviewItemRepository(self.engine)
        self._counter = 0
        self._listings: dict[ListingId, Listing] = {}
        self.mediator: Mediator = build_mediator(
            engine=self.engine,
            clock=self.clock,
            offer_catalog=build_collected_offer_catalog(self.engine, sources, ()),
            coupon_catalog=InMemoryCouponCatalog(),
            cashback_catalog=InMemoryCashbackCatalog(),
            source_connectors=InMemorySourceConnectors({source: FakeSourceConnector() for source in sources}),
        )

    def product(
        self,
        name: str,
        ean: str | None = None,
        *,
        brand: str | None = None,
        model: str | None = None,
        mpn: str | None = None,
    ) -> ProductId:
        product = Product(
            ProductId.new(), name, ProductIdentifiers.from_texts(() if ean is None else (ean,), brand, model, mpn)
        )
        assert self.products.add(product) == Ok(None)
        return product.product_id

    def listing(
        self,
        source: str,
        product: ProductId | None,
        *,
        hours_ago: float = 1,
        price: str | None = "100.00",
        condition: Condition = Condition.NEW,
        seller: str = "store",
        stock: int | None = None,
        closed: bool = False,
    ) -> ListingId:
        self._counter += 1
        source_id = next(each.source_id for each in self.sources if each.name == source)
        listing = Listing(
            ListingId.new(),
            source_id,
            str(self._counter),
            Seller(seller, seller),
            f"https://shop.example/{self._counter}",
            "Part",
            condition,
            product_id=None if product is None else str(product.value),
            closed_at=NOW if closed else None,
        )
        self._listings[listing.listing_id] = listing
        self.snapshot(listing.listing_id, hours_ago=hours_ago, price=price, stock=stock)
        return listing.listing_id

    def snapshot(
        self, listing_id: ListingId, *, hours_ago: float = 1, price: str | None = "100.00", stock: int | None = None
    ) -> None:
        """Another sighting of a listing; a sighting without a price must say the stock is 0."""
        listing = self._listings[listing_id]
        run = CollectionRun.start(listing.source_id, NOW)
        snapshot = PriceSnapshot(
            listing_id,
            run.run_id,
            None if price is None else Money.of(price),
            None,
            stock,
            NOW - timedelta(hours=hours_ago),
            False,
        )
        self.runs.add(run)
        self.listings.record(listing, snapshot)

    def awaiting_review(self, product: ProductId, *, product_ids: tuple[ProductId, ...] = ()) -> ListingId:
        listing_id = self.listing("Kabum", None)
        candidates = tuple(ReviewCandidate(each, MatchBasis.TEXT, 80) for each in (product, *product_ids))
        self.review_items.save(ReviewItem.opened(listing_id.value, JudgedCodes(), candidates, NOW))
        return listing_id

    def source_fails(self, source: str) -> None:
        source_id = next(each.source_id for each in self.sources if each.name == source)
        failed = CollectionRun.start(source_id, NOW).read_failed(ConnectorFailure(FailureKind.TIMEOUT, "slow"))
        failed = failed.finish(NOW)
        self.runs.add(failed)
        health = SourceHealth.after(failed, 0, None)
        assert health is not None
        self.health.save(health)

    def counts(self) -> dict[str, int]:
        """The number of rows of every table, to prove that a read changed nothing."""
        with self.engine.connect() as connection:
            tables = [row[0] for row in connection.execute(text("select name from sqlite_master where type = 'table'"))]
            return {
                table: connection.execute(text(f'select count(*) from "{table}"')).scalar_one()
                for table in sorted(tables)
            }

    def report(self, content: str | bytes) -> Result[CoverageReportView, UnreadableShoppingList | NoHandlerRegistered]:
        return self.mediator.send(CoverageReport(content))

    def report_view(self, content: str | bytes) -> CoverageReportView:
        result = self.report(content)
        assert isinstance(result, Ok), result
        return result.value

    def unreadable(self, content: str | bytes) -> UnreadableShoppingList:
        result = self.report(content)
        assert isinstance(result, Err)
        assert isinstance(result.error, UnreadableShoppingList)
        return result.error

    def dispose(self) -> None:
        self.engine.dispose()
