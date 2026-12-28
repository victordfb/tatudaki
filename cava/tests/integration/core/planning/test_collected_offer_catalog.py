from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine

from cava.app.composition_root import build_collected_offer_catalog
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.application.ports.collection_run_repository import CollectionRunRepository
from cava.core.collection.application.ports.listing_repository import ListingRepository
from cava.core.collection.application.ports.source_health_repository import SourceHealthRepository
from cava.core.collection.domain.collection_run import CollectionRun
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.domain.source_health import SourceHealth
from cava.core.collection.infrastructure.in_memory import (
    InMemoryCollectionRunRepository,
    InMemoryListingRepository,
    InMemorySourceHealthRepository,
)
from cava.core.collection.infrastructure.persistence.sqlite_collection_run_repository import (
    SqliteCollectionRunRepository,
)
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.collection.infrastructure.persistence.sqlite_source_health_repository import (
    SqliteSourceHealthRepository,
)
from cava.core.identification.application.ports.match_decision_repository import MatchDecisionRepository
from cava.core.identification.domain.match_decision import Conflict, Unmatched
from cava.core.identification.domain.product import Product
from cava.core.identification.domain.product import ProductId as IdentifiedProductId
from cava.core.identification.infrastructure.in_memory import InMemoryMatchDecisionRepository
from cava.core.identification.infrastructure.persistence.sqlite_match_decision_repository import (
    SqliteMatchDecisionRepository,
)
from cava.core.identification.infrastructure.persistence.sqlite_product_repository import SqliteProductRepository
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, ProductId
from cava.core.planning.infrastructure.collected_offer_catalog import CollectedOfferCatalog, SourceShippingRate
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

NOW = datetime(2026, 12, 20, 10, 0, 0, 123456, tzinfo=BUSINESS_TIME_ZONE)
KABUM, MERCADO_LIVRE = Source(SourceId("kabum"), "Kabum"), Source(SourceId("mercado-livre"), "Mercado Livre")
SOURCES = (KABUM, MERCADO_LIVRE)
RATES = (
    SourceShippingRate("Kabum", Money.of("25.00"), Money.of("500.00")),
    SourceShippingRate("Mercado Livre", Money.of("19.90")),
)
SSD, GPU = IdentifiedProductId.new(), IdentifiedProductId.new()
PLANNED = frozenset({ProductId(str(SSD.value))})


@dataclass(frozen=True)
class Stores:
    runs: CollectionRunRepository
    listings: ListingRepository
    source_health: SourceHealthRepository
    decisions: MatchDecisionRepository


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    for product_id in (SSD, GPU):
        assert SqliteProductRepository(engine).add(Product(product_id, "Part")) == Ok(None)
    return engine


def a_listing(external_id: str, source: Source, seller: Seller, product: IdentifiedProductId | None = SSD) -> Listing:
    return Listing(
        ListingId.new(),
        source.source_id,
        external_id,
        seller,
        f"https://shop.example/{external_id}",
        "Part",
        Condition.REFURBISHED if external_id == "3" else Condition.NEW,
        per_customer_limit=3 if external_id == "1" else None,
        product_id=None if product is None else str(product.value),
    )


def fill(every_store: tuple[Stores, ...]) -> list[Listing]:
    """The same data in each: every kind of listing, snapshot, decision and health that the catalog reads."""
    kabum, same_name = Seller("kabum", "KaBuM!"), [Seller(number, "Loja X", "98%") for number in ("123", "456")]
    linked = [
        a_listing("1", KABUM, kabum),
        a_listing("2", MERCADO_LIVRE, same_name[0]),
        a_listing("3", MERCADO_LIVRE, same_name[1]),
    ]
    sold_out, only_suspect = a_listing("4", KABUM, kabum), a_listing("5", KABUM, kabum)
    other_product, closed = a_listing("6", KABUM, kabum, GPU), a_listing("7", KABUM, kabum).closed(NOW)
    conflicts = [a_listing(number, MERCADO_LIVRE, same_name[0], None) for number in ("8", "9")]
    unmatched = a_listing("10", KABUM, kabum, None)
    card, pix = Money.of("300.00"), Money.of("270.00")
    seen: list[tuple[Listing, Money | None, Money | None, int | None, int, bool]] = [
        (linked[0], card, pix, 5, 9, False),
        (linked[0], Money.of("30.00"), None, 1, 3, True),
        (linked[1], card, None, None, 9, False),
        (linked[1], Money.of("290.00"), None, 7, 3, False),
        (linked[2], None, pix, None, 30, False),
        (sold_out, card, None, 1, 9, False),
        (sold_out, None, None, 0, 3, False),
        (only_suspect, card, None, None, 3, True),
        *((listing, card, None, None, 3, False) for listing in (other_product, closed, *conflicts, unmatched)),
    ]
    for listing, card_price, pix_price, stock, hours_ago, suspect in seen:
        run = CollectionRun.start(listing.source_id, NOW)
        snapshot = PriceSnapshot(
            listing.listing_id, run.run_id, card_price, pix_price, stock, NOW - timedelta(hours=hours_ago), suspect
        )
        for stores in every_store:
            stores.runs.add(run)
            stores.listings.record(listing, snapshot)
    failure = ConnectorFailure(FailureKind.TIMEOUT, "slow")
    failed = CollectionRun.start(MERCADO_LIVRE.source_id, NOW).read_failed(failure).finish(NOW)
    health = SourceHealth.after(failed, 0, None)
    assert health is not None
    for stores in every_store:
        stores.runs.add(failed)
        stores.source_health.save(health)
        stores.decisions.save(conflicts[0].listing_id.value, Conflict(SSD, GPU), NOW)
        stores.decisions.save(conflicts[1].listing_id.value, Conflict(GPU, SSD), NOW)
        stores.decisions.save(unmatched.listing_id.value, Unmatched(), NOW)
    return linked


def test_the_catalog_over_the_database_answers_as_over_memory(engine: Engine) -> None:
    in_memory = Stores(
        InMemoryCollectionRunRepository(),
        InMemoryListingRepository(),
        InMemorySourceHealthRepository(),
        InMemoryMatchDecisionRepository(),
    )
    in_database = Stores(
        SqliteCollectionRunRepository(engine),
        SqliteListingRepository(engine),
        SqliteSourceHealthRepository(engine),
        SqliteMatchDecisionRepository(engine),
    )
    linked = fill((in_memory, in_database))
    over_memory = CollectedOfferCatalog(
        in_memory.listings, in_memory.source_health, in_memory.decisions, SOURCES, RATES
    )
    over_database = build_collected_offer_catalog(engine, SOURCES, RATES)

    offers = over_database.offers_for(PLANNED)

    assert offers == over_memory.offers_for(PLANNED)
    assert [offer.offer_id.value for offer in offers] == [str(listing.listing_id.value) for listing in linked]
    assert [offer.unit_prices for offer in offers] == [
        {PaymentMethod.CARD: Money.of("300.00"), PaymentMethod.PIX: Money.of("270.00")},
        {PaymentMethod.CARD: Money.of("290.00")},
        {PaymentMethod.PIX: Money.of("270.00")},
    ]
    assert [offer.available_units for offer in offers] == [3, 7, None]
    groups = [offer.order_group for offer in offers]
    assert groups == [
        OrderGroup("Kabum"),
        OrderGroup("Mercado Livre", "Loja X (123)"),
        OrderGroup("Mercado Livre", "Loja X (456)"),
    ]
    names = frozenset({"Kabum", "Mercado Livre"})
    for catalog in (over_database, over_memory):
        assert [rule.fee for rule in catalog.shipping_rules_for(frozenset(groups))] == [
            Money.of("25.00"),
            Money.of("19.90"),
            Money.of("19.90"),
        ]
        assert catalog.pix_rules_for(names) == ()
        assert catalog.failing_sources_for(names) == {"Mercado Livre"}
        assert catalog.listings_awaiting_review_for(PLANNED) == 2


def test_an_empty_database_gives_nothing(engine: Engine) -> None:
    catalog = build_collected_offer_catalog(engine, SOURCES, RATES)

    assert catalog.offers_for(PLANNED) == ()
    assert catalog.offers_for(frozenset()) == ()
    assert catalog.listings_awaiting_review_for(PLANNED) == 0
    assert catalog.failing_sources_for(frozenset({"Kabum"})) == frozenset()
