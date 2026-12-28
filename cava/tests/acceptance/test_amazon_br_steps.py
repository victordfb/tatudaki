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
from cava.core.collection.infrastructure.connectors.amazon_br.amazon_br_connector import AMAZON_BR, AmazonBrConnector
from cava.core.collection.infrastructure.connectors.kabum.kabum_connector import KABUM, KabumConnector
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
from tests.conftest import SavedPages, amazon_br_page, changed, kabum_page

scenarios("amazon_br.feature")

NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
SITE = "https://www.amazon.com.br"
SEARCH = "ryzen"
SEARCH_URL = f"{SITE}/s?k={SEARCH}"
RYZEN = amazon_br_page("product_ryzen_5_7600")
RYZEN_ASIN = "B0CXAMD760"
THIRD_PARTY = amazon_br_page("product_third_party")
SOURCE = AMAZON_BR.source_id.value


def product_page(html: str, asin: str) -> str:
    return changed(html, 'value="B0CXAMD760"', f'value="{asin}"')


def asin_url(asin: str) -> str:
    return f"{SITE}/dp/{asin}"


@dataclass
class World:
    """`CollectOffers` through the real mediator, database and connectors, over saved pages."""

    engine: Engine
    clock: FakeClock
    pages: SavedPages
    mediator: Mediator
    asin: str = RYZEN_ASIN
    seller: str = "amazon-br"
    before: Listing | None = None
    outcomes: dict[str, SourceRunOutcome] = field(default_factory=dict)

    @property
    def listings(self) -> SqliteListingRepository:
        return SqliteListingRepository(self.engine)

    def search_finds(self, *asins: str) -> None:
        links = "".join(f'<a href="/dp/{asin}">x</a>' for asin in asins)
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
        return self.listings.open_listings_of(AMAZON_BR.source_id)

    def listing(self, seller: str | None = None, asin: str | None = None) -> Listing:
        listing = self.listings.find(ListingKey(AMAZON_BR.source_id, seller or self.seller, asin or self.asin))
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
            sold_by_the_source = listing.seller.external_id == AMAZON_BR.source_id.value
            offers.append(
                Offer(
                    offer_id=OfferId(listing.external_id),
                    product_id=ProductId("ryzen-5-7600"),
                    order_group=OrderGroup(AMAZON_BR.name, None if sold_by_the_source else listing.seller.public_name),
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
        source_connectors=InMemorySourceConnectors({KABUM: KabumConnector(pages), AMAZON_BR: AmazonBrConnector(pages)}),
    )
    yield World(engine, clock, pages, mediator)
    engine.dispose()


@given('the saved Amazon BR page of "Ryzen 5 7600"')
def the_ryzen_page(world: World) -> None:
    world.search_finds(RYZEN_ASIN)
    world.pages.serve(asin_url(RYZEN_ASIN), RYZEN)


@given('the "Ryzen 5 7600" listing sold by Amazon is open')
def the_ryzen_listing(world: World) -> None:
    the_ryzen_page(world)
    world.collect(SEARCH)
    world.before = world.listing()
    assert world.outcome.snapshots == 1


@given('its page now shows the seller "Loja Exemplo"')
def the_page_shows_another_seller(world: World) -> None:
    world.pages.serve(asin_url(RYZEN_ASIN), THIRD_PARTY)


@given("its page now shows a sold-out product with no seller")
def the_page_is_sold_out(world: World) -> None:
    world.pages.serve(asin_url(RYZEN_ASIN), amazon_br_page("product_sold_out_no_seller"))


@given('Amazon sells one product and the seller "Loja Exemplo" sells another')
def two_sellers(world: World) -> None:
    world.search_finds(RYZEN_ASIN, "B0CEXAMP02")
    world.pages.serve(asin_url(RYZEN_ASIN), RYZEN)
    world.pages.serve(asin_url("B0CEXAMP02"), product_page(THIRD_PARTY, "B0CEXAMP02"))


@given("the only price of a product is for Prime members")
def the_only_price_is_prime(world: World) -> None:
    world.search_finds(RYZEN_ASIN)
    world.pages.serve(asin_url(RYZEN_ASIN), amazon_br_page("product_prime_only"))


@given("Amazon BR has 3 open listings")
def three_open_listings(world: World) -> None:
    asins = ("B0CEXAMP01", "B0CEXAMP02", "B0CEXAMP03")
    for asin in asins:
        world.pages.serve(asin_url(asin), product_page(RYZEN, asin))
    world.search_finds(*asins)
    world.collect(SEARCH)
    assert world.outcome.snapshots == 3
    world.asin = "B0CEXAMP02"
    world.before = world.listing()


@given(parsers.parse("the page of the second one is damaged: {damage}"))
def the_second_page_is_damaged(world: World, damage: str) -> None:
    page = product_page(RYZEN, "B0CEXAMP02")
    price = (
        '<span class="a-price priceToPay"><span class="a-offscreen">R$ 1.176,35</span>'
        '<span aria-hidden="true">R$ 1.176,35</span></span>'
    )
    damaged = {
        "no title": changed(page, 'id="productTitle"', 'id="otherTitle"'),
        "contradictory main prices": changed(
            page, price, price + price.replace("1.176,35", "1.180,00").replace("<span aria-hidden", "<span hidden")
        ),
        "an unknown availability": changed(page, "Em estoque", "Disponível em 3 semanas"),
        "a title cut inside a char": changed(
            page, "Processador AMD Ryzen 5 7600, 6-Core, 12-Threads, 3.8GHz, AM5</span>", "\ud83d</span>"
        ),
    }
    if damage == "an address led to a product":
        world.pages.serve(asin_url("B0CEXAMP02"), page, final_url=asin_url("B0CEXAMP09"))
    else:
        world.pages.serve(asin_url("B0CEXAMP02"), damaged[damage])


@given("every Amazon BR page is damaged")
def every_page_is_damaged(world: World) -> None:
    world.pages.serve(SEARCH_URL, "<p>Confirme que é humano</p>")


@when("Amazon BR is searched")
def amazon_is_searched(world: World) -> None:
    world.collect(SEARCH)


@when("Amazon BR is collected again")
def amazon_is_collected_again(world: World) -> None:
    world.clock.advance(timedelta(hours=3))
    world.collect()


@when("Kabum and Amazon BR are searched")
def both_are_searched(world: World) -> None:
    product = "https://www.kabum.com.br/produto/520369/exemplo"
    world.pages.serve(f"https://www.kabum.com.br/busca/{SEARCH}", f'<main><a href="{product}">x</a></main>')
    world.pages.serve(product, kabum_page("product_ryzen_5_7600"))
    world.collect(SEARCH, sources=("amazon-br", "kabum"))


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


@then("there are 2 open listings with one snapshot each")
def two_open_listings(world: World) -> None:
    listings = world.open_listings()
    assert {(listing.external_id, listing.seller.external_id) for listing in listings} == {
        (RYZEN_ASIN, "amazon-br"),
        ("B0CEXAMP02", "A2EXAMPLE0001"),
    }
    assert [len(world.snapshots(listing)) for listing in listings] == [1, 1]


@then(parsers.parse('their planning offers belong to the order groups "{first}" and "{second}"'))
def the_order_groups(world: World, first: str, second: str) -> None:
    assert {offer.order_group.display_name for offer in world.planning_offers()} == {first, second}


@then("the listing of Amazon is closed and keeps its snapshot")
def amazon_listing_is_closed(world: World) -> None:
    amazon = world.listing("amazon-br")
    assert not amazon.is_open
    assert len(world.snapshots(amazon)) == 1


@then(parsers.parse('the same product is an open listing of "{seller}" with 1 snapshot'))
def the_product_is_a_listing_of_another_seller(world: World, seller: str) -> None:
    listing = world.listing(seller)
    assert listing.is_open
    assert listing.listing_id != world.listing("amazon-br").listing_id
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
    assert world.listings.find(ListingKey(AMAZON_BR.source_id, "amazon-br", RYZEN_ASIN)) is None


@then(parsers.re(r"the Amazon BR run completes with (?P<failed>\d) failed reads? and (?P<snapshots>\d) snapshots?"))
def the_run_completes(world: World, failed: str, snapshots: str) -> None:
    outcome = world.outcome
    assert (outcome.status, outcome.failed_reads, outcome.snapshots) == ("completed", int(failed), int(snapshots))


@then("the second listing is open and unchanged")
def the_second_listing_is_unchanged(world: World) -> None:
    assert world.listing() == world.before
    assert world.listing().is_open
    assert len(world.snapshots()) == 1


@then('the Amazon BR run fails as "unreadable"')
def the_amazon_run_fails(world: World) -> None:
    outcome = world.outcome
    assert (outcome.status, outcome.failure_kind, outcome.snapshots) == ("failed", "unreadable", 0)


@then("the Kabum run completes with 1 snapshot")
def the_kabum_run_completes(world: World) -> None:
    outcome = world.outcomes["kabum"]
    assert (outcome.status, outcome.snapshots) == ("completed", 1)
