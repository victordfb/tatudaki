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
from cava.core.collection.infrastructure.connectors.terabyte.terabyte_connector import TERABYTE, TerabyteConnector
from cava.core.collection.infrastructure.in_memory import InMemorySourceConnectors
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.planning.domain.offer import Offer, OfferId, ShippingRule
from cava.core.planning.domain.plan_problem import PlanProblem
from cava.core.planning.domain.shopping_list import Line
from cava.core.planning.domain.values import Condition as PlanningCondition
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, ProductId, Quantity
from cava.core.planning.infrastructure.in_memory import (
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok
from tests.conftest import SavedPages, changed, kabum_page, pichau_page, terabyte_page

scenarios("terabyte.feature")

NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
SITE = "https://www.terabyteshop.com.br"
SEARCH = "ryzen"
SEARCH_URL = f"{SITE}/busca?str={SEARCH}"
RYZEN = terabyte_page("product_ryzen_5_7600")
CARD_ONLY = terabyte_page("product_card_only")
UNAVAILABLE = terabyte_page("product_unavailable")


@dataclass
class World:
    """`CollectOffers` through the real mediator, database and connectors, over saved pages."""

    engine: Engine
    clock: FakeClock
    pages: SavedPages
    mediator: Mediator
    number: str = "21621"
    before: Listing | None = None
    outcomes: dict[str, SourceRunOutcome] = field(default_factory=dict)

    @property
    def listings(self) -> SqliteListingRepository:
        return SqliteListingRepository(self.engine)

    @property
    def address(self) -> str:
        return address_of(self.number)

    def search_finds(self, *numbers: str) -> None:
        links = "".join(f'<a href="{address_of(number)}">x</a>' for number in numbers)
        self.pages.serve(SEARCH_URL, f"<main>{links}</main>")

    def has_product(self, number: str, html: str) -> None:
        self.number = number
        self.search_finds(number)
        self.pages.serve(self.address, html)

    def collect(self, *searches: str, sources: tuple[str, ...] = ("terabyte",)) -> None:
        self.pages.loaded_at = self.clock.now()
        result = self.mediator.send(CollectOffers(searches, sources))
        assert isinstance(result, Ok)
        self.outcomes = {outcome.source: outcome for outcome in result.value.runs}

    def listing(self) -> Listing:
        listing = self.listings.find(ListingKey(TERABYTE.source_id, "terabyte", self.number))
        assert listing is not None
        return listing

    def snapshots(self) -> tuple[PriceSnapshot, ...]:
        return self.listings.snapshots_of(self.listing().listing_id)


def address_of(number: str) -> str:
    return f"{SITE}/produto/{number}/exemplo"


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    clock, pages = FakeClock(NOW), SavedPages()
    connectors = {
        KABUM: KabumConnector(pages),
        PICHAU: PichauConnector(pages),
        TERABYTE: TerabyteConnector(pages),
    }
    mediator = build_mediator(
        engine=engine,
        clock=clock,
        offer_catalog=InMemoryOfferCatalog((), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=InMemorySourceConnectors(connectors),
    )
    yield World(engine, clock, pages, mediator)
    engine.dispose()


@given("a saved Terabyte page with a card price only and no PIX rule configured")
def the_card_only_page(world: World) -> None:
    world.has_product("21700", CARD_ONLY)


@given('the saved Terabyte page of "Ryzen 5 7600"')
def the_ryzen_page(world: World) -> None:
    world.has_product("21621", RYZEN)


@given('the "Ryzen 5 7600" listing of Terabyte is open')
def the_ryzen_listing(world: World) -> None:
    the_ryzen_page(world)
    world.collect(SEARCH)
    world.before = world.listing()


@given("its address now leads to the same number with a new name")
def the_product_was_renamed(world: World) -> None:
    world.pages.serve(world.address, RYZEN, final_url=f"{SITE}/produto/21621/novo-nome")


@given("a Terabyte listing seen in stock")
def a_listing_seen_in_stock(world: World) -> None:
    in_stock = changed(changed(UNAVAILABLE, "OutOfStock", "InStock"), "Produto indisponível", "R$ 399,90 no PIX")
    world.has_product("21800", in_stock)
    world.collect(SEARCH)
    [snapshot] = world.snapshots()
    assert (snapshot.stock, snapshot.pix_price) == (None, Money.of("399.90"))


@given('its page now shows "Produto indisponível"')
def the_page_shows_unavailable(world: World) -> None:
    world.pages.serve(world.address, UNAVAILABLE)


@given("Terabyte has 3 open listings")
def three_open_listings(world: World) -> None:
    for number in ("1", "2", "3"):
        world.pages.serve(address_of(number), RYZEN)
    world.search_finds("1", "2", "3")
    world.collect(SEARCH)
    assert world.outcomes["terabyte"].snapshots == 3
    world.number = "2"
    world.before = world.listing()


@given("the address of the second one now leads to another product")
def the_second_address_leads_to_another_product(world: World) -> None:
    world.pages.serve(world.address, RYZEN, final_url=address_of("99"))


@given(parsers.parse("the page of the second one is damaged: {damage}"))
def the_second_page_is_damaged(world: World, damage: str) -> None:
    damaged = {
        "no JSON-LD": "<p>Confirme que é humano</p>",
        "prices that are missing": RYZEN.replace("R$", "BRL"),
        "a price with no payment method": changed(RYZEN, "à vista com 15% de desconto no PIX", "à vista"),
        "two different PIX prices": changed(RYZEN, "<button>", "<p>R$ 977,43 no PIX</p><button>"),
        "a title cut inside a char": changed(RYZEN, '"name": "Processador', '"name": "\\ud83dProcessador'),
        "another seller": changed(RYZEN, "<strong>Terabyte</strong>", "<strong>Outra Loja</strong>"),
    }
    world.pages.serve(world.address, damaged[damage])


@given("every Terabyte page is damaged")
def every_page_is_damaged(world: World) -> None:
    world.pages.serve(SEARCH_URL, "<p>Confirme que é humano</p>")


@when("Terabyte is searched")
def terabyte_is_searched(world: World) -> None:
    world.collect(SEARCH)
    outcome = world.outcomes["terabyte"]
    assert (outcome.status, outcome.snapshots, outcome.failed_reads) == ("completed", 1, 0)


@when("Terabyte is collected again")
def terabyte_is_collected_again(world: World) -> None:
    world.clock.advance(timedelta(hours=3))
    world.collect()


@when("Kabum, Pichau and Terabyte are searched")
def all_are_searched(world: World) -> None:
    kabum = "https://www.kabum.com.br/produto/520369/exemplo"
    world.pages.serve(f"https://www.kabum.com.br/busca/{SEARCH}", f'<main><a href="{kabum}">x</a></main>')
    world.pages.serve(kabum, kabum_page("product_ryzen_5_7600"))
    pichau = "https://www.pichau.com.br/processador-amd-ryzen-5-7600"
    pichau_results = f'<main><a data-cy="list-product" href="{pichau}">x</a></main>'
    world.pages.serve(f"https://www.pichau.com.br/search?q={SEARCH}", pichau_results)
    world.pages.serve(pichau, pichau_page("product_ryzen_5_7600"))
    world.collect(SEARCH, sources=("terabyte", "kabum", "pichau"))


@then("its snapshot has card R$ 899.00 and no PIX price")
def the_snapshot_has_only_a_card_price(world: World) -> None:
    [snapshot] = world.snapshots()
    assert (snapshot.card_price, snapshot.pix_price) == (Money.of("899.00"), None)


@then("its planning offer has only a card price")
def the_offer_has_only_a_card_price(world: World) -> None:
    [snapshot] = world.snapshots()
    product, group = ProductId("power-supply"), OrderGroup("terabyte")
    shown = {PaymentMethod.CARD: snapshot.card_price, PaymentMethod.PIX: snapshot.pix_price}
    offer = Offer(
        offer_id=OfferId("offer"),
        product_id=product,
        order_group=group,
        condition=PlanningCondition.NEW,
        unit_prices=frozendict({method: price for method, price in shown.items() if price is not None}),
        stock=snapshot.stock,
        per_customer_limit=world.listing().per_customer_limit,
        seen_at=snapshot.seen_at,
        expected_arrival=None,
    )
    line = Line(1, "Fonte", Quantity(1), (product,), used_allowed=False, refs=())
    shipping = ShippingRule(group, Money.zero())

    problem = PlanProblem.build([line], [offer], [shipping], pix_rules=(), planned_at=NOW)

    assert isinstance(problem, Ok)
    [planned] = problem.value.offers
    assert planned.unit_prices == {PaymentMethod.CARD: Money.of("899.00")}


@then("its snapshot has card R$ 1,149.90 and PIX R$ 977.42")
def the_snapshot_has_both_prices(world: World) -> None:
    [snapshot] = world.snapshots()
    assert (snapshot.card_price, snapshot.pix_price) == (Money.of("1149.90"), Money.of("977.42"))
    assert snapshot.seen_at == NOW


@then("its stock is unknown, which means available")
def the_stock_is_unknown(world: World) -> None:
    [snapshot] = world.snapshots()
    assert snapshot.stock is None


@then(parsers.parse('its EAN is "{ean}", its MPN is "{mpn}" and its brand is "{brand}"'))
def the_listing_has_codes(world: World, ean: str, mpn: str, brand: str) -> None:
    identifiers = world.listing().identifiers
    assert (identifiers.gtin, identifiers.mpn, identifiers.brand) == (ean, mpn, brand)


@then('its condition is new and its seller is "terabyte"')
def the_listing_is_new_and_sold_by_terabyte(world: World) -> None:
    assert (world.listing().condition, world.listing().seller.external_id) == (Condition.NEW, "terabyte")


@then("it has 2 snapshots and the last one has stock 0")
def the_last_snapshot_is_out_of_stock(world: World) -> None:
    first, last = world.snapshots()
    assert (first.stock, last.stock) == (None, 0)
    assert (last.card_price, last.pix_price) == (None, None)


@then("the listing is open")
def the_listing_is_open(world: World) -> None:
    assert world.listing().is_open


@then("it is the same listing, with the new address and 2 snapshots")
def the_listing_moved(world: World) -> None:
    assert world.before is not None
    assert world.listing().listing_id == world.before.listing_id
    assert world.listing().is_open
    assert world.listing().url == f"{SITE}/produto/21621/novo-nome"
    assert len(world.snapshots()) == 2
    assert len(world.listings.open_listings_of(TERABYTE.source_id)) == 1


@then(parsers.re(r"the Terabyte run completes with (?P<failed>\d) failed reads? and (?P<snapshots>\d) snapshots?"))
def the_terabyte_run_completes(world: World, failed: str, snapshots: str) -> None:
    outcome = world.outcomes["terabyte"]
    assert (outcome.status, outcome.failed_reads, outcome.snapshots) == ("completed", int(failed), int(snapshots))


@then("the second listing is open and unchanged")
def the_second_listing_is_unchanged(world: World) -> None:
    assert world.listing() == world.before
    assert world.listing().is_open
    assert len(world.snapshots()) == 1


@then("Terabyte still has 3 listings")
def no_listing_was_added(world: World) -> None:
    open_listings = world.listings.open_listings_of(TERABYTE.source_id)
    assert {listing.external_id for listing in open_listings} == {"1", "2", "3"}


@then('the Terabyte run fails as "unreadable"')
def the_terabyte_run_fails(world: World) -> None:
    outcome = world.outcomes["terabyte"]
    assert (outcome.status, outcome.failure_kind, outcome.snapshots) == ("failed", "unreadable", 0)


@then(parsers.re(r"the (?P<source>Kabum|Pichau) run completes with 1 snapshot"))
def the_other_run_completes(world: World, source: str) -> None:
    outcome = world.outcomes[source.lower()]
    assert (outcome.status, outcome.snapshots) == ("completed", 1)
