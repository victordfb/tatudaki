from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import Engine

from cava.app.composition_root import build_mediator
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.application.commands.collect_offers import CollectOffers
from cava.core.collection.application.ports.source_connector import SourceConnector
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, Seller
from cava.core.collection.domain.observation import ObservedListing
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.connectors.pichau.pichau_connector import PICHAU, PichauConnector
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector, InMemorySourceConnectors
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.identification.application.commands.identify_product import IdentifyProduct, ListingIdentification
from cava.core.identification.application.ports.match_decision_repository import StoredMatchDecision
from cava.core.identification.domain.match_decision import Conflict, Linked, MatchBasis, MatchDecision, Unmatched
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.identification.infrastructure.persistence.sqlite_match_decision_repository import (
    SqliteMatchDecisionRepository,
)
from cava.core.identification.infrastructure.persistence.sqlite_product_repository import SqliteProductRepository
from cava.core.planning.infrastructure.in_memory import (
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok
from tests.conftest import SavedPages, changed, pichau_page

scenarios("product_identification.feature")

NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
SEARCH = "ryzen"
PICHAU_SITE = "https://www.pichau.com.br"
RYZEN_SLUG = "processador-amd-ryzen-5-7600"
KABUM, TERABYTE = (Source(SourceId(name.lower()), name) for name in ("Kabum", "Terabyte"))
SOURCES = {source.name: source for source in (KABUM, TERABYTE, PICHAU)}
CODES = r'EAN "(?P<ean>\d+)"(, brand "(?P<brand>\w+)" and MPN "(?P<mpn>[\w-]+)")?'
SHOWS = parsers.re(rf"(?P<name>Kabum|Terabyte) shows a (?P<condition>new|used) item with {CODES}$")


@dataclass
class World:
    """`CollectOffers` and `IdentifyProduct` through the real mediator and database.

    Pichau is the real connector over its saved page; Kabum and Terabyte follow a script.
    """

    engine: Engine
    clock: FakeClock
    pages: SavedPages
    fakes: dict[str, FakeSourceConnector]
    mediator: Mediator
    shown: set[str] = field(default_factory=set)
    products: dict[str, ProductId] = field(default_factory=dict)
    identified: dict[str, ListingIdentification] = field(default_factory=dict)
    after_collection: tuple[Listing, tuple[PriceSnapshot, ...], StoredMatchDecision | None] | None = None

    def add_product(self, name: str, identifiers: ProductIdentifiers) -> None:
        product = Product(ProductId.new(), name, identifiers)
        assert SqliteProductRepository(self.engine).add(product) == Ok(None)
        self.products[name] = product.product_id

    def collect(self) -> None:
        self.clock.advance(timedelta(hours=3))
        self.pages.loaded_at = self.clock.now()
        sources = tuple(sorted(SOURCES[name].source_id.value for name in self.shown))
        result = self.mediator.send(CollectOffers((SEARCH,), sources))
        assert isinstance(result, Ok)
        assert [(run.status, run.snapshots) for run in result.value.runs] == [("completed", 1)] * len(sources)

    def identify(self) -> None:
        result = self.mediator.send(IdentifyProduct())
        assert isinstance(result, Ok)
        by_id = {entry.listing_id: entry for entry in result.value.listings}
        self.identified = {name: by_id.pop(self.listing(name).listing_id.value) for name in self.shown}
        assert by_id == {}

    def listing(self, name: str) -> Listing:
        [listing] = SqliteListingRepository(self.engine).open_listings_of(SOURCES[name].source_id)
        return listing

    def state(self, name: str) -> tuple[Listing, tuple[PriceSnapshot, ...], StoredMatchDecision | None]:
        listing = self.listing(name)
        return (
            listing,
            SqliteListingRepository(self.engine).snapshots_of(listing.listing_id),
            SqliteMatchDecisionRepository(self.engine).get(listing.listing_id.value),
        )

    def decision(self, name: str) -> MatchDecision:
        _, _, stored = self.state(name)
        assert stored is not None
        return stored.decision


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    clock, pages = FakeClock(NOW), SavedPages()
    fakes = {source.name: FakeSourceConnector() for source in (KABUM, TERABYTE)}
    connectors: dict[Source, SourceConnector] = {
        KABUM: fakes["Kabum"],
        TERABYTE: fakes["Terabyte"],
        PICHAU: PichauConnector(pages),
    }
    mediator = build_mediator(
        engine=engine,
        clock=clock,
        offer_catalog=InMemoryOfferCatalog((), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=InMemorySourceConnectors(connectors),
    )
    yield World(engine, clock, pages, fakes, mediator)
    engine.dispose()


@given(parsers.parse('product "{name}" has EAN "{ean}"'))
@when(parsers.parse('product "{name}" is added with EAN "{ean}"'))
def a_product_with_an_ean(world: World, name: str, ean: str) -> None:
    world.add_product(name, ProductIdentifiers.from_texts((ean,)))


@given(parsers.parse('product "{name}" has brand "{brand}" and MPN "{mpn}"'))
def a_product_with_an_mpn(world: World, name: str, brand: str, mpn: str) -> None:
    world.add_product(name, ProductIdentifiers.from_texts(brand=brand, mpn=mpn))


@given(parsers.parse('the saved Pichau page of "Ryzen 5 7600" shows EAN "{ean}"'))
def the_pichau_page(world: World, ean: str) -> None:
    link = f'<main><a data-cy="list-product" href="/{RYZEN_SLUG}">x</a></main>'
    page = changed(pichau_page("product_ryzen_5_7600"), '"gtin13": "0730143314442"', f'"gtin13": "{ean}"')
    world.pages.serve(f"{PICHAU_SITE}/search?q={SEARCH}", link)
    world.pages.serve(f"{PICHAU_SITE}/{RYZEN_SLUG}", page)
    world.shown.add("Pichau")


@given(SHOWS)
@when(SHOWS)
def a_source_shows(world: World, name: str, condition: str, ean: str, brand: str | None, mpn: str | None) -> None:
    source_id = SOURCES[name].source_id
    observation = ObservedListing(
        source_id=source_id,
        external_id="42",
        seller=Seller(source_id.value, name),
        url=f"https://{source_id.value}.example/42",
        title="Item",
        condition=Condition(condition),
        card_price=Money.of("999.90"),
        pix_price=None,
        stock=None,
        seen_at=world.clock.now(),
        identifiers=ListingIdentifiers(gtin=ean, brand=brand, mpn=mpn),
    )
    world.fakes[name].answer_search(SEARCH, Ok((observation,)))
    world.shown.add(name)


@when("the sources are collected and the listings identified")
def collected_and_identified(world: World) -> None:
    world.collect()
    world.identify()


@when("the sources are collected again")
def collected_again(world: World) -> None:
    world.collect()
    world.after_collection = world.state("Kabum")


@when("the listings are identified")
def listings_are_identified(world: World) -> None:
    world.clock.advance(timedelta(minutes=1))
    world.identify()


@then(parsers.re(r'the (?P<name>\w+) listing is linked to "(?P<product>\w+)" with basis "(?P<basis>EAN|MPN)"'))
def the_listing_is_linked(world: World, name: str, product: str, basis: str) -> None:
    product_id, entry = world.products[product], world.identified[name]
    assert (entry.outcome, entry.product_id, entry.basis) == ("linked", product_id.value, basis)
    assert (entry.gtin_product_id, entry.mpn_product_id) == (None, None)
    assert world.listing(name).product_id == str(product_id.value)
    assert world.decision(name) == Linked(product_id, MatchBasis(basis))


@then("the Kabum listing is new and the Terabyte listing is used")
def the_conditions_differ(world: World) -> None:
    assert (world.listing("Kabum").condition, world.listing("Terabyte").condition) == (Condition.NEW, Condition.USED)


@then(
    parsers.parse(
        'the Kabum listing is in conflict between "{by_ean}" by EAN and "{by_mpn}" by MPN, and has no product'
    )
)
def the_listing_is_in_conflict(world: World, by_ean: str, by_mpn: str) -> None:
    gtin_product, mpn_product = world.products[by_ean], world.products[by_mpn]
    entry = world.identified["Kabum"]
    assert (entry.outcome, entry.product_id, entry.basis) == ("conflict", None, None)
    assert (entry.gtin_product_id, entry.mpn_product_id) == (gtin_product.value, mpn_product.value)
    assert world.listing("Kabum").product_id is None
    assert world.decision("Kabum") == Conflict(gtin_product, mpn_product)


@then("the Kabum listing is unmatched and has no product")
def the_listing_is_unmatched(world: World) -> None:
    listing_id = world.listing("Kabum").listing_id.value
    assert world.identified["Kabum"] == ListingIdentification(listing_id, "unmatched")
    assert world.listing("Kabum").product_id is None
    assert world.decision("Kabum") == Unmatched()


@then(parsers.parse('the Kabum listing has 2 snapshots and still belongs to "{product}"'))
def the_link_survives(world: World, product: str) -> None:
    listing, snapshots, _ = world.state("Kabum")
    assert len(snapshots) == 2
    assert listing.product_id == str(world.products[product].value)


@then("nothing changed since the last collection")
def nothing_changed(world: World) -> None:
    assert world.after_collection is not None
    assert world.state("Kabum") == world.after_collection
