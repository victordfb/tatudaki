from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import Engine

from cava.app.composition_root import build_mediator
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.application.commands.collect_offers import CollectOffers, SourceRunOutcome
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition, ListingKey
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.infrastructure.connectors.kabum.kabum_connector import KABUM, KabumConnector
from cava.core.collection.infrastructure.connectors.magazine_luiza.magazine_luiza_connector import (
    MAGAZINE_LUIZA,
    MagazineLuizaConnector,
)
from cava.core.collection.infrastructure.in_memory import InMemorySourceConnectors
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.planning.domain.offer import Offer, OfferId
from cava.core.planning.domain.values import Condition as PlanningCondition
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, ProductId
from cava.core.planning.infrastructure.in_memory import (
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok
from tests.conftest import SavedPages, changed, kabum_page, magazine_luiza_page

scenarios("magazine_luiza.feature")

NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
SITE = "https://www.magazineluiza.com.br"
SEARCH = "ryzen"
SEARCH_URL = f"{SITE}/busca/{SEARCH}/"
RYZEN = magazine_luiza_page("product_ryzen_5_7600")
RYZEN_CODE = "ghe0ba2bj1"
OTHER_CODE = "kc5de7e3gb"
THIRD_CODE = "238980500"
THIRD_PARTY = magazine_luiza_page("product_third_party")
SOURCE = MAGAZINE_LUIZA.source_id.value
MAGALU = "magazine-luiza"
LOJA = "loja-exemplo"
TITLE = '<h1 data-testid="heading-product-title">Processador AMD Ryzen 5 7600, 6-Core, 12-Threads, 3.8GHz, AM5</h1>'
PRICE = '<span data-testid="price-value">R$ 1.176,35</span>'
BUY_BOX = '<div data-testid="mod-buybox"><p>Restam 3 unidades</p><button>Adicionar à sacola</button></div>'


def code_url(code: str) -> str:
    return f"{SITE}/p/{code}/"


@dataclass
class World:
    """`CollectOffers` through the real mediator, database and connectors, over saved pages."""

    engine: Engine
    clock: FakeClock
    pages: SavedPages
    mediator: Mediator
    code: str = RYZEN_CODE
    seller: str = MAGALU
    before: Listing | None = None
    outcomes: dict[str, SourceRunOutcome] = field(default_factory=dict)

    @property
    def listings(self) -> SqliteListingRepository:
        return SqliteListingRepository(self.engine)

    def search_finds(self, *codes: str) -> None:
        links = "".join(f'<a href="/p/{code}/">x</a>' for code in codes)
        self.pages.serve(SEARCH_URL, f"<main>{links}</main>")

    def collect(self, *searches: str, sources: tuple[str, ...] = (SOURCE,)) -> None:
        self.pages.loaded_at = self.clock.now()
        result = self.mediator.send(CollectOffers(searches, sources))
        assert isinstance(result, Ok)
        self.outcomes = {outcome.source: outcome for outcome in result.value.runs}

    @property
    def outcome(self) -> SourceRunOutcome:
        return self.outcomes[SOURCE]

    def open_listings(self) -> tuple[Listing, ...]:
        return self.listings.open_listings_of(MAGAZINE_LUIZA.source_id)

    def listing(self, seller: str | None = None, code: str | None = None) -> Listing:
        listing = self.listings.find(ListingKey(MAGAZINE_LUIZA.source_id, seller or self.seller, code or self.code))
        assert listing is not None
        return listing

    def snapshots(self, listing: Listing | None = None) -> tuple[PriceSnapshot, ...]:
        return self.listings.snapshots_of((listing or self.listing()).listing_id)

    def planning_offers(self) -> list[Offer]:
        """What the planning catalog builds from the stored data: one order group per seller."""
        offers = []
        for listing in self.open_listings():
            snapshot = self.snapshots(listing)[-1]
            shown = {PaymentMethod.CARD: snapshot.card_price, PaymentMethod.PIX: snapshot.pix_price}
            sold_by_the_source = listing.seller.external_id == MAGAZINE_LUIZA.source_id.value
            offers.append(
                Offer(
                    offer_id=OfferId(listing.external_id),
                    product_id=ProductId("ryzen-5-7600"),
                    order_group=OrderGroup(
                        MAGAZINE_LUIZA.name, None if sold_by_the_source else listing.seller.public_name
                    ),
                    condition=PlanningCondition(listing.condition.value),
                    unit_prices=frozendict({method: price for method, price in shown.items() if price is not None}),
                    stock=snapshot.stock,
                    per_customer_limit=listing.per_customer_limit,
                    seen_at=snapshot.seen_at,
                    expected_arrival=None,
                )
            )
        return offers


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    clock, pages = FakeClock(NOW), SavedPages()
    mediator = build_mediator(
        engine=engine,
        clock=clock,
        offer_catalog=InMemoryOfferCatalog((), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=InMemorySourceConnectors(
            {KABUM: KabumConnector(pages), MAGAZINE_LUIZA: MagazineLuizaConnector(pages)}
        ),
    )
    yield World(engine, clock, pages, mediator)
    engine.dispose()


@given('the saved Magazine Luiza page of "Ryzen 5 7600"')
def the_ryzen_page(world: World) -> None:
    world.search_finds(RYZEN_CODE)
    world.pages.serve(code_url(RYZEN_CODE), RYZEN)


@given('the "Ryzen 5 7600" listing sold by Magazine Luiza is open')
def the_ryzen_listing(world: World) -> None:
    the_ryzen_page(world)
    world.collect(SEARCH)
    world.before = world.listing()
    assert world.outcome.snapshots == 1


@given('its page now shows the seller "Loja Exemplo"')
def the_page_shows_another_seller(world: World) -> None:
    world.pages.serve(code_url(RYZEN_CODE), THIRD_PARTY)


@given("its page now shows a sold-out product with no seller")
def the_page_is_sold_out(world: World) -> None:
    world.pages.serve(code_url(RYZEN_CODE), magazine_luiza_page("product_sold_out_no_seller"))


@given('Magazine Luiza sells one product and the seller "Loja Exemplo" sells another')
def two_sellers(world: World) -> None:
    world.search_finds(RYZEN_CODE, OTHER_CODE)
    world.pages.serve(code_url(RYZEN_CODE), RYZEN)
    world.pages.serve(code_url(OTHER_CODE), THIRD_PARTY)


@given("the only price of a product is for Clube Magalu members")
def the_only_price_is_for_members(world: World) -> None:
    world.search_finds(RYZEN_CODE)
    world.pages.serve(code_url(RYZEN_CODE), magazine_luiza_page("product_member_only"))


@given("Magazine Luiza has 3 open listings")
def three_open_listings(world: World) -> None:
    codes = (RYZEN_CODE, OTHER_CODE, THIRD_CODE)
    for code in codes:
        world.pages.serve(code_url(code), RYZEN)
    world.search_finds(*codes)
    world.collect(SEARCH)
    assert world.outcome.snapshots == 3
    world.code = OTHER_CODE
    world.before = world.listing()


@given(parsers.parse("the page of the second one is damaged: {damage}"))
def the_second_page_is_damaged(world: World, damage: str) -> None:
    damaged = {
        "no title": changed(RYZEN, 'data-testid="heading-product-title"', 'data-testid="other-title"'),
        "contradictory main prices": changed(RYZEN, PRICE, PRICE + PRICE.replace("1.176,35", "1.180,00")),
        "an unknown availability": changed(RYZEN, BUY_BOX, '<div data-testid="mod-buybox"><p>Em breve</p></div>'),
        "a title cut inside a char": changed(
            RYZEN, TITLE, TITLE.replace("Processador AMD Ryzen 5 7600, 6-Core, 12-Threads, 3.8GHz, AM5", "\ud83d")
        ),
    }
    if damage == "an address led to another product":
        world.pages.serve(code_url(OTHER_CODE), RYZEN, final_url=code_url("hb6jkc4ef9"))
    else:
        world.pages.serve(code_url(OTHER_CODE), damaged[damage])


@given("every Magazine Luiza page is damaged")
def every_page_is_damaged(world: World) -> None:
    world.pages.serve(SEARCH_URL, "<p>Confirme que é humano</p>")


@when("Magazine Luiza is searched")
def magazine_luiza_is_searched(world: World) -> None:
    world.collect(SEARCH)


@when("Magazine Luiza is collected again")
def magazine_luiza_is_collected_again(world: World) -> None:
    world.clock.advance(timedelta(hours=3))
    world.collect()


@when("Kabum and Magazine Luiza are searched")
def both_are_searched(world: World) -> None:
    product = "https://www.kabum.com.br/produto/520369/exemplo"
    world.pages.serve(f"https://www.kabum.com.br/busca/{SEARCH}", f'<main><a href="{product}">x</a></main>')
    world.pages.serve(product, kabum_page("product_ryzen_5_7600"))
    world.collect(SEARCH, sources=(SOURCE, "kabum"))


@then("its snapshot has card R$ 1,176.35 and PIX R$ 999.90")
def the_snapshot_has_both_prices(world: World) -> None:
    [snapshot] = world.snapshots()
    assert (snapshot.card_price, snapshot.pix_price) == (Money.of("1176.35"), Money.of("999.90"))
    assert snapshot.seen_at == NOW


@then("its stock is unknown, which means available")
def the_stock_is_unknown(world: World) -> None:
    [snapshot] = world.snapshots()
    assert snapshot.stock is None


@then(parsers.parse('its EAN is "{ean}", its MPN is "{mpn}" and its brand is "{brand}"'))
def the_listing_has_codes(world: World, ean: str, mpn: str, brand: str) -> None:
    identifiers = world.listing().identifiers
    assert (identifiers.gtin, identifiers.mpn, identifiers.brand) == (ean, mpn, brand)


@then(parsers.parse('its condition is new and its seller is "{seller}"'))
def the_listing_is_new_and_sold_by(world: World, seller: str) -> None:
    assert (world.listing().condition, world.listing().seller.external_id) == (Condition.NEW, seller)


@then(parsers.parse('its external id is the product code "{code}"'))
def the_external_id_is_the_code(world: World, code: str) -> None:
    assert world.listing().external_id == code
    assert world.listing().url == code_url(code)


@then("there are 2 open listings with one snapshot each")
def two_open_listings(world: World) -> None:
    listings = world.open_listings()
    assert {(listing.external_id, listing.seller.external_id) for listing in listings} == {
        (RYZEN_CODE, MAGALU),
        (OTHER_CODE, LOJA),
    }
    assert [len(world.snapshots(listing)) for listing in listings] == [1, 1]


@then(parsers.parse('their planning offers belong to the order groups "{first}" and "{second}"'))
def the_order_groups(world: World, first: str, second: str) -> None:
    assert {offer.order_group.display_name for offer in world.planning_offers()} == {first, second}


@then("the listing of Magazine Luiza is closed and keeps its snapshot")
def magazine_luiza_listing_is_closed(world: World) -> None:
    magalu = world.listing(MAGALU)
    assert not magalu.is_open
    assert len(world.snapshots(magalu)) == 1


@then(parsers.parse('the same product is an open listing of "{seller}" with 1 snapshot'))
def the_product_is_a_listing_of_another_seller(world: World, seller: str) -> None:
    listing = world.listing(seller)
    assert listing.is_open
    assert listing.listing_id != world.listing(MAGALU).listing_id
    assert len(world.snapshots(listing)) == 1


@then("the listing has 2 snapshots and the last one has stock 0 and no price")
def the_last_snapshot_is_out_of_stock(world: World) -> None:
    first, last = world.snapshots()
    assert first.stock is None
    assert (last.stock, last.card_price, last.pix_price) == (0, None, None)


@then("the listing is open")
def the_listing_is_open(world: World) -> None:
    assert world.listing().is_open
    assert len(world.open_listings()) == 1


@then(parsers.parse('the run fails as "{kind}" with 0 snapshots'))
def the_run_fails(world: World, kind: str) -> None:
    outcome = world.outcome
    assert (outcome.status, outcome.failure_kind, outcome.snapshots) == ("failed", kind, 0)


@then("nothing is stored for the product")
def nothing_is_stored(world: World) -> None:
    assert world.open_listings() == ()
    assert world.listings.find(ListingKey(MAGAZINE_LUIZA.source_id, MAGALU, RYZEN_CODE)) is None


@then(
    parsers.re(r"the Magazine Luiza run completes with (?P<failed>\d) failed reads? and (?P<snapshots>\d) snapshots?")
)
def the_run_completes(world: World, failed: str, snapshots: str) -> None:
    outcome = world.outcome
    assert (outcome.status, outcome.failed_reads, outcome.snapshots) == ("completed", int(failed), int(snapshots))


@then("the second listing is open and unchanged")
def the_second_listing_is_unchanged(world: World) -> None:
    assert world.listing() == world.before
    assert world.listing().is_open
    assert len(world.snapshots()) == 1


@then('the Magazine Luiza run fails as "unreadable"')
def the_magazine_luiza_run_fails(world: World) -> None:
    outcome = world.outcome
    assert (outcome.status, outcome.failure_kind, outcome.snapshots) == ("failed", "unreadable", 0)


@then("the Kabum run completes with 1 snapshot")
def the_kabum_run_completes(world: World) -> None:
    outcome = world.outcomes["kabum"]
    assert (outcome.status, outcome.snapshots) == ("completed", 1)
