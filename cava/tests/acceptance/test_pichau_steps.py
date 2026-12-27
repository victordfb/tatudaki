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
from cava.core.collection.infrastructure.connectors.pichau.pichau_connector import PICHAU, PichauConnector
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
from tests.conftest import SavedPages, changed, kabum_page, pichau_page

scenarios("pichau.feature")

NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
SITE = "https://www.pichau.com.br"
SEARCH = "ryzen"
SEARCH_URL = f"{SITE}/search?q={SEARCH}"
RYZEN = pichau_page("product_ryzen_5_7600")
RYZEN_SLUG, RYZEN_SKU = "processador-amd-ryzen-5-7600", "PCH-RYZEN-7600"
UNAVAILABLE = pichau_page("product_unavailable")
UNAVAILABLE_SLUG, UNAVAILABLE_SKU = "memoria-exemplo-16gb-ddr5", "PCH-MEM-16GB"


def ryzen_page(slug: str, sku: str) -> str:
    page = changed(RYZEN, f'"sku": "{RYZEN_SKU}",', f'"sku": "{sku}",')
    return changed(page, f'"url_key": "{RYZEN_SLUG}",', f'"url_key": "{slug}",')


@dataclass
class World:
    """`CollectOffers` through the real mediator, database and connectors, over saved pages."""

    engine: Engine
    clock: FakeClock
    pages: SavedPages
    mediator: Mediator
    sku: str = RYZEN_SKU
    before: Listing | None = None
    outcomes: dict[str, SourceRunOutcome] = field(default_factory=dict)

    @property
    def listings(self) -> SqliteListingRepository:
        return SqliteListingRepository(self.engine)

    def search_finds(self, *slugs: str) -> None:
        links = "".join(f'<a data-cy="list-product" href="/{slug}">x</a>' for slug in slugs)
        self.pages.serve(SEARCH_URL, f"<main>{links}</main>")

    def collect(self, *searches: str, sources: tuple[str, ...] = ("pichau",)) -> None:
        self.pages.loaded_at = self.clock.now()
        result = self.mediator.send(CollectOffers(searches, sources))
        assert isinstance(result, Ok)
        self.outcomes = {outcome.source: outcome for outcome in result.value.runs}

    def listing(self) -> Listing:
        listing = self.listings.find(ListingKey(PICHAU.source_id, "pichau", self.sku))
        assert listing is not None
        return listing

    def snapshots(self) -> tuple[PriceSnapshot, ...]:
        return self.listings.snapshots_of(self.listing().listing_id)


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
        source_connectors=InMemorySourceConnectors({KABUM: KabumConnector(pages), PICHAU: PichauConnector(pages)}),
    )
    yield World(engine, clock, pages, mediator)
    engine.dispose()


@given('the saved Pichau page of "Ryzen 5 7600"')
def the_ryzen_page(world: World) -> None:
    world.search_finds(RYZEN_SLUG)
    world.pages.serve(f"{SITE}/{RYZEN_SLUG}", RYZEN)


@given('the "Ryzen 5 7600" listing of Pichau is open')
def the_ryzen_listing(world: World) -> None:
    the_ryzen_page(world)
    world.collect(SEARCH)
    world.before = world.listing()


@given("its address now leads to the same product at a new address")
def the_product_was_renamed(world: World) -> None:
    page = ryzen_page("novo-nome", RYZEN_SKU)
    world.pages.serve(f"{SITE}/{RYZEN_SLUG}", page, final_url=f"{SITE}/novo-nome")


@given("a Pichau listing seen in stock")
def a_listing_seen_in_stock(world: World) -> None:
    in_stock = changed(changed(UNAVAILABLE, '"OUT_OF_STOCK"', '"IN_STOCK"'), "OutOfStock", "InStock")
    in_stock = changed(in_stock, "Produto indisponível", "Em estoque")
    world.sku = UNAVAILABLE_SKU
    world.search_finds(UNAVAILABLE_SLUG)
    world.pages.serve(f"{SITE}/{UNAVAILABLE_SLUG}", in_stock)
    world.collect(SEARCH)
    [snapshot] = world.snapshots()
    assert snapshot.stock is None


@given('its page now shows "Produto indisponível"')
def the_page_shows_unavailable(world: World) -> None:
    world.pages.serve(f"{SITE}/{UNAVAILABLE_SLUG}", UNAVAILABLE)


@given("Pichau has 3 open listings")
def three_open_listings(world: World) -> None:
    for number in (1, 2, 3):
        world.pages.serve(f"{SITE}/produto-{number}", ryzen_page(f"produto-{number}", f"SKU-{number}"))
    world.search_finds("produto-1", "produto-2", "produto-3")
    world.collect(SEARCH)
    assert world.outcomes["pichau"].snapshots == 3
    world.sku = "SKU-2"
    world.before = world.listing()


@given("the address of the second one now leads to another product")
def the_second_address_leads_to_another_product(world: World) -> None:
    page = ryzen_page("outro-produto", "SKU-OUTRO")
    world.pages.serve(f"{SITE}/produto-2", page, final_url=f"{SITE}/outro-produto")


@given(parsers.parse("the page of the second one is damaged: {damage}"))
def the_second_page_is_damaged(world: World, damage: str) -> None:
    page = ryzen_page("produto-2", "SKU-2")
    damaged = {
        "no embedded data": "<p>Confirme que é humano</p>",
        "prices that are missing": changed(page, '"pichau_prices"', '"unrelated"'),
        "a title cut inside a char": changed(page, '"SKU-2",\n        "name": "', '"SKU-2",\n        "name": "\\ud83d'),
        "a SKU cut inside a char": changed(page, '"sku": "SKU-2"', '"sku": "SKU-2\\ud83d"'),
        "another seller": changed(page, "<strong>Pichau</strong>", "<strong>Outra Loja</strong>"),
    }
    world.pages.serve(f"{SITE}/produto-2", damaged[damage])


@given("every Pichau page is damaged")
def every_page_is_damaged(world: World) -> None:
    world.pages.serve(SEARCH_URL, "<p>Confirme que é humano</p>")


@when("Pichau is searched")
def pichau_is_searched(world: World) -> None:
    world.collect(SEARCH)
    outcome = world.outcomes["pichau"]
    assert (outcome.status, outcome.snapshots, outcome.failed_reads) == ("completed", 1, 0)


@when("Pichau is collected again")
def pichau_is_collected_again(world: World) -> None:
    world.clock.advance(timedelta(hours=3))
    world.collect()


@when("Kabum and Pichau are searched")
def both_are_searched(world: World) -> None:
    product = "https://www.kabum.com.br/produto/520369/exemplo"
    world.pages.serve(f"https://www.kabum.com.br/busca/{SEARCH}", f'<main><a href="{product}">x</a></main>')
    world.pages.serve(product, kabum_page("product_ryzen_5_7600"))
    world.collect(SEARCH, sources=("pichau", "kabum"))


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


@then('its condition is new and its seller is "pichau"')
def the_listing_is_new_and_sold_by_pichau(world: World) -> None:
    assert (world.listing().condition, world.listing().seller.external_id) == (Condition.NEW, "pichau")


@then("it has 2 snapshots and the last one has stock 0")
def the_last_snapshot_is_out_of_stock(world: World) -> None:
    assert [snapshot.stock for snapshot in world.snapshots()] == [None, 0]


@then("a planning offer with the last snapshot provides 0 units")
def an_offer_provides_no_unit(world: World) -> None:
    snapshot = world.snapshots()[-1]
    assert snapshot.card_price == Money.of("470.47")
    assert snapshot.pix_price == Money.of("399.90")
    offer = Offer(
        offer_id=OfferId("offer"),
        product_id=ProductId("memory"),
        order_group=OrderGroup("pichau"),
        condition=PlanningCondition.NEW,
        unit_prices=frozendict({PaymentMethod.CARD: snapshot.card_price, PaymentMethod.PIX: snapshot.pix_price}),
        stock=snapshot.stock,
        per_customer_limit=world.listing().per_customer_limit,
        seen_at=snapshot.seen_at,
        expected_arrival=None,
    )
    assert offer.available_units == 0


@then("the listing is open")
def the_listing_is_open(world: World) -> None:
    assert world.listing().is_open


@then("it is the same listing, with the new address and 2 snapshots")
def the_listing_moved(world: World) -> None:
    assert world.before is not None
    assert world.listing().listing_id == world.before.listing_id
    assert world.listing().is_open
    assert world.listing().url == f"{SITE}/novo-nome"
    assert len(world.snapshots()) == 2
    assert len(world.listings.open_listings_of(PICHAU.source_id)) == 1


@then(parsers.re(r"the Pichau run completes with (?P<failed>\d) failed reads? and (?P<snapshots>\d) snapshots?"))
def the_pichau_run_completes(world: World, failed: str, snapshots: str) -> None:
    outcome = world.outcomes["pichau"]
    assert (outcome.status, outcome.failed_reads, outcome.snapshots) == ("completed", int(failed), int(snapshots))


@then("the second listing is open and unchanged")
def the_second_listing_is_unchanged(world: World) -> None:
    assert world.listing() == world.before
    assert world.listing().is_open
    assert len(world.snapshots()) == 1


@then("Pichau still has 3 listings")
def no_listing_was_added(world: World) -> None:
    open_listings = world.listings.open_listings_of(PICHAU.source_id)
    assert {listing.external_id for listing in open_listings} == {"SKU-1", "SKU-2", "SKU-3"}


@then('the Pichau run fails as "unreadable"')
def the_pichau_run_fails(world: World) -> None:
    outcome = world.outcomes["pichau"]
    assert (outcome.status, outcome.failure_kind, outcome.snapshots) == ("failed", "unreadable", 0)


@then("the Kabum run completes with 1 snapshot")
def the_kabum_run_completes(world: World) -> None:
    outcome = world.outcomes["kabum"]
    assert (outcome.status, outcome.snapshots) == ("completed", 1)
