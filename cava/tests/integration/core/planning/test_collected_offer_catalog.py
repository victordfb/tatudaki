from dataclasses import dataclass
from datetime import date, datetime, timedelta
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
from cava.core.identification.application.ports.review_item_repository import ReviewItemRepository
from cava.core.identification.domain.match_decision import MatchBasis
from cava.core.identification.domain.product import Product
from cava.core.identification.domain.product import ProductId as IdentifiedProductId
from cava.core.identification.domain.review_item import (
    AnswerKind,
    JudgedCodes,
    ReviewAnswer,
    ReviewCandidate,
    ReviewItem,
)
from cava.core.identification.infrastructure.in_memory import InMemoryProductRepository, InMemoryReviewItemRepository
from cava.core.identification.infrastructure.persistence.sqlite_product_repository import SqliteProductRepository
from cava.core.identification.infrastructure.persistence.sqlite_review_item_repository import (
    SqliteReviewItemRepository,
)
from cava.core.planning.domain.offer import FeeCharge, ShippingBasis, ShippingRule
from cava.core.planning.domain.plan_problem import MissingShippingRules, PlanProblem
from cava.core.planning.domain.shopping_list import Line
from cava.core.planning.domain.source_shipping import SourceShippingEstimate, SourceShippingRate
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, ProductId, Quantity
from cava.core.planning.infrastructure.collected_offer_catalog import CollectedOfferCatalog
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok

NOW = datetime(2026, 12, 20, 10, 0, 0, 123456, tzinfo=BUSINESS_TIME_ZONE)
FRIDAY = datetime(2026, 12, 18, 9, 0, tzinfo=BUSINESS_TIME_ZONE)
MONDAY = datetime(2026, 12, 21, 9, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM_ESTIMATE = SourceShippingEstimate("Kabum", Money.of("45.00"), 2, 5)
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
    review_items: ReviewItemRepository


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
    asked = [a_listing(number, MERCADO_LIVRE, same_name[0], None) for number in ("8", "9", "11", "12", "13")]
    closed_and_asked = a_listing("14", KABUM, kabum, None).closed(NOW)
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
        *(
            (listing, card, None, None, 3, False)
            for listing in (other_product, closed, *asked, closed_and_asked, unmatched)
        ),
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
    by_codes = ReviewCandidate(SSD, MatchBasis.EAN), ReviewCandidate(GPU, MatchBasis.MPN)
    by_text = (ReviewCandidate(SSD, MatchBasis.TEXT, 80),)
    of_another = (ReviewCandidate(GPU, MatchBasis.TEXT, 80),)
    questions = zip(
        [*asked, closed_and_asked], [by_codes, by_text, of_another, by_codes, by_text, by_codes], strict=True
    )
    items = [ReviewItem.opened(each.listing_id.value, JudgedCodes(), found, NOW) for each, found in questions]
    items[3] = items[3].answered(ReviewAnswer(AnswerKind.IGNORE), NOW)
    items[4] = items[4].withdrawn(NOW)
    for stores in every_store:
        stores.runs.add(failed)
        stores.source_health.save(health)
        for item in items:
            stores.review_items.save(item)
    return linked


def test_the_catalog_over_the_database_answers_as_over_memory(engine: Engine) -> None:
    in_memory = Stores(
        InMemoryCollectionRunRepository(),
        InMemoryListingRepository(),
        InMemorySourceHealthRepository(),
        InMemoryReviewItemRepository(InMemoryProductRepository()),
    )
    in_database = Stores(
        SqliteCollectionRunRepository(engine),
        SqliteListingRepository(engine),
        SqliteSourceHealthRepository(engine),
        SqliteReviewItemRepository(engine),
    )
    linked = fill((in_memory, in_database))
    over_memory = CollectedOfferCatalog(
        in_memory.listings, in_memory.source_health, in_memory.review_items, SOURCES, RATES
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


def record(
    listings: ListingRepository,
    listing: Listing,
    *,
    card_price: str = "300.00",
    seen_at: datetime = NOW,
    suspect: bool = False,
) -> None:
    run = CollectionRun.start(listing.source_id, NOW)
    snapshot = PriceSnapshot(listing.listing_id, run.run_id, Money.of(card_price), None, None, seen_at, suspect)
    listings.record(listing, snapshot)


def an_in_memory_catalog(
    listings: ListingRepository,
    *,
    rates: tuple[SourceShippingRate, ...] = RATES,
    estimates: tuple[SourceShippingEstimate, ...] = (),
) -> CollectedOfferCatalog:
    return CollectedOfferCatalog(
        listings,
        InMemorySourceHealthRepository(),
        InMemoryReviewItemRepository(InMemoryProductRepository()),
        SOURCES,
        rates,
        estimates,
    )


def test_an_offer_arrives_from_the_estimate_of_its_source() -> None:
    listings = InMemoryListingRepository()
    record(listings, a_listing("1", KABUM, Seller("kabum", "KaBuM!")), seen_at=FRIDAY)
    catalog = an_in_memory_catalog(listings, estimates=(KABUM_ESTIMATE,))

    [offer] = catalog.offers_for(PLANNED)

    assert (offer.expected_arrival, offer.arrival_is_estimated) == (date(2026, 12, 30), True)
    [rule] = catalog.shipping_rules_for(frozenset({offer.order_group}))
    assert (rule.fee, rule.free_shipping_threshold, rule.charge, rule.basis) == (
        Money.of("25.00"),
        Money.of("500.00"),
        FeeCharge.PER_ORDER,
        ShippingBasis.RULE,
    )


def test_the_arrival_comes_from_the_trusted_snapshot_after_a_suspect_one() -> None:
    listings = InMemoryListingRepository()
    listing = a_listing("1", KABUM, Seller("kabum", "KaBuM!"))
    record(listings, listing, card_price="300.00", seen_at=FRIDAY)
    record(listings, listing, card_price="250.00", seen_at=MONDAY, suspect=True)
    catalog = an_in_memory_catalog(listings, estimates=(KABUM_ESTIMATE,))

    [offer] = catalog.offers_for(PLANNED)

    assert offer.unit_prices == {PaymentMethod.CARD: Money.of("300.00")}
    assert (offer.expected_arrival, offer.arrival_is_estimated) == (date(2026, 12, 30), True)


def test_two_sellers_of_one_source_share_the_estimate_each_from_its_own_snapshot() -> None:
    listings = InMemoryListingRepository()
    seller_a, seller_b = Seller("123", "Loja X"), Seller("456", "Loja X")
    record(listings, a_listing("1", MERCADO_LIVRE, seller_a), seen_at=FRIDAY)
    record(listings, a_listing("2", MERCADO_LIVRE, seller_b), seen_at=MONDAY)
    estimate = SourceShippingEstimate("Mercado Livre", Money.of("45.00"), 2, 5)
    catalog = an_in_memory_catalog(listings, rates=(), estimates=(estimate,))

    offers = catalog.offers_for(PLANNED)

    assert [(offer.order_group, offer.expected_arrival, offer.arrival_is_estimated) for offer in offers] == [
        (OrderGroup("Mercado Livre", "Loja X (123)"), date(2026, 12, 30), True),
        (OrderGroup("Mercado Livre", "Loja X (456)"), date(2026, 12, 31), True),
    ]
    assert catalog.shipping_rules_for(frozenset(offer.order_group for offer in offers)) == (
        ShippingRule(
            OrderGroup("Mercado Livre", "Loja X (123)"),
            Money.of("45.00"),
            None,
            FeeCharge.PER_ORDER,
            ShippingBasis.ESTIMATE,
        ),
        ShippingRule(
            OrderGroup("Mercado Livre", "Loja X (456)"),
            Money.of("45.00"),
            None,
            FeeCharge.PER_ORDER,
            ShippingBasis.ESTIMATE,
        ),
    )


@pytest.mark.parametrize(
    ("estimates", "message"),
    [
        (
            (SourceShippingEstimate("Amazon", Money.of("10.00"), 1, 1),),
            "a shipping estimate for the unknown source Amazon",
        ),
        (
            (
                SourceShippingEstimate("Kabum", Money.of("10.00"), 1, 1),
                SourceShippingEstimate("Kabum", Money.of("12.00"), 2, 2),
            ),
            "two shipping estimates for Kabum",
        ),
    ],
    ids=["unknown", "duplicate"],
)
def test_a_shipping_estimate_for_an_unknown_or_repeated_source_is_rejected(
    estimates: tuple[SourceShippingEstimate, ...], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        an_in_memory_catalog(InMemoryListingRepository(), estimates=estimates)


def test_shipping_rules_take_the_rule_over_the_estimate_and_omit_a_source_with_neither() -> None:
    listings = InMemoryListingRepository()
    record(listings, a_listing("1", KABUM, Seller("kabum", "KaBuM!")))
    record(listings, a_listing("2", MERCADO_LIVRE, Seller("123", "Loja X")))
    catalog = an_in_memory_catalog(
        listings,
        rates=(
            SourceShippingRate("Kabum", Money.of("25.00")),
            SourceShippingRate("Mercado Livre", Money.of("19.90")),
        ),
        estimates=(KABUM_ESTIMATE,),
    )
    groups = frozenset({OrderGroup("Kabum"), OrderGroup("Mercado Livre", "Loja X"), OrderGroup("Amazon")})

    assert catalog.shipping_rules_for(groups) == (
        ShippingRule(OrderGroup("Kabum"), Money.of("25.00"), None, FeeCharge.PER_ORDER, ShippingBasis.RULE),
        ShippingRule(
            OrderGroup("Mercado Livre", "Loja X"),
            Money.of("19.90"),
            None,
            FeeCharge.PER_ORDER,
            ShippingBasis.RULE,
        ),
    )


def test_a_source_without_rate_or_estimate_has_no_rule_and_no_arrival() -> None:
    listings = InMemoryListingRepository()
    record(listings, a_listing("1", KABUM, Seller("kabum", "KaBuM!")))
    catalog = an_in_memory_catalog(listings, rates=(), estimates=())

    [offer] = catalog.offers_for(PLANNED)
    rules = catalog.shipping_rules_for(frozenset({offer.order_group}))

    assert rules == ()
    assert (offer.expected_arrival, offer.arrival_is_estimated) == (None, False)
    result = PlanProblem.build(
        [Line(1, "SSD", Quantity(1), (ProductId(str(SSD.value)),), False, ())],
        (offer,),
        rules,
        planned_at=NOW,
    )
    assert isinstance(result, Err)
    assert isinstance(result.error, MissingShippingRules)
    assert result.error.order_groups == (OrderGroup("Kabum"),)


def test_the_database_catalog_reads_the_shipping_estimates(engine: Engine) -> None:
    run = CollectionRun.start(KABUM.source_id, NOW)
    listing = a_listing("1", KABUM, Seller("kabum", "KaBuM!"))
    snapshot = PriceSnapshot(listing.listing_id, run.run_id, Money.of("300.00"), None, None, FRIDAY, False)
    SqliteCollectionRunRepository(engine).add(run)
    SqliteListingRepository(engine).record(listing, snapshot)
    catalog = build_collected_offer_catalog(engine, SOURCES, (), (KABUM_ESTIMATE,))

    [offer] = catalog.offers_for(PLANNED)

    assert (offer.expected_arrival, offer.arrival_is_estimated) == (date(2026, 12, 30), True)
    assert [rule.basis for rule in catalog.shipping_rules_for(frozenset({offer.order_group}))] == [
        ShippingBasis.ESTIMATE
    ]
