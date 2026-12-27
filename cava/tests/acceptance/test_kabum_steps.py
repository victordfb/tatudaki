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
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, ListingKey, Seller
from cava.core.collection.domain.observation import ObservedListing
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.connectors.kabum.kabum_connector import KABUM, KabumConnector
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector, InMemorySourceConnectors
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
from tests.conftest import SavedPages, changed, kabum_page

scenarios("kabum.feature")

NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
PICHAU = Source(SourceId("pichau"), "Pichau")
SITE = "https://www.kabum.com.br"
SEARCH = "ryzen"
RYZEN = kabum_page("product_ryzen_5_7600")
PRICES = '"price": 1099.9,\n        "priceWithDiscount": 989.91,'
CODE_AND_NAME = '"code": 520369,\n        "name": "Processador AMD'


def product_url(external_id: str) -> str:
    return f"{SITE}/produto/{external_id}/exemplo"


def ryzen_page(external_id: str) -> str:
    return changed(RYZEN, '"code": 520369,', f'"code": {external_id},')


def partner_page_cut_inside_a_char(external_id: str) -> str:
    page = changed(kabum_page("product_marketplace"), '"code": 200401,', f'"code": {external_id},')
    return changed(page, '"sellerName": "Loja Exemplo"', '"sellerName": "Loja Exemplo \\ud83d"')


@dataclass
class World:
    """`CollectOffers` through the real mediator, database and Kabum connector, over saved pages."""

    engine: Engine
    clock: FakeClock
    pages: SavedPages
    pichau: FakeSourceConnector
    mediator: Mediator
    key: ListingKey = field(default_factory=lambda: ListingKey(KABUM.source_id, "kabum", "520369"))
    outcomes: dict[str, SourceRunOutcome] = field(default_factory=dict)

    @property
    def listings(self) -> SqliteListingRepository:
        return SqliteListingRepository(self.engine)

    def search_finds(self, *external_ids: str) -> None:
        links = "".join(f'<a href="{product_url(external_id)}">x</a>' for external_id in external_ids)
        self.pages.serve(f"{SITE}/busca/{SEARCH}", f"<main>{links}</main>")

    def collect(self, *searches: str, sources: tuple[str, ...] = ("kabum",)) -> None:
        self.pages.loaded_at = self.clock.now()
        result = self.mediator.send(CollectOffers(searches, sources))
        assert isinstance(result, Ok)
        self.outcomes = {outcome.source: outcome for outcome in result.value.runs}

    def listing(self) -> Listing:
        listing = self.listings.find(self.key)
        assert listing is not None
        return listing

    def snapshots(self) -> tuple[PriceSnapshot, ...]:
        return self.listings.snapshots_of(self.listing().listing_id)


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    clock, pages, pichau = FakeClock(NOW), SavedPages(), FakeSourceConnector()
    mediator = build_mediator(
        engine=engine,
        clock=clock,
        offer_catalog=InMemoryOfferCatalog((), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=InMemorySourceConnectors({KABUM: KabumConnector(pages), PICHAU: pichau}),
    )
    yield World(engine, clock, pages, pichau, mediator)
    engine.dispose()


def serve_product(world: World, external_id: str, html: str, seller_id: str = "kabum") -> None:
    world.search_finds(external_id)
    world.pages.serve(product_url(external_id), html)
    world.key = ListingKey(KABUM.source_id, seller_id, external_id)


@given('the saved Kabum page of "Ryzen 5 7600"')
def the_ryzen_page(world: World) -> None:
    serve_product(world, "520369", RYZEN)


@given('the saved Kabum page of a product with "limite de 2 por CPF" in stock')
def a_page_with_a_limit(world: World) -> None:
    serve_product(world, "200201", kabum_page("product_limit_per_cpf"))


@given("the saved Kabum page of a product sold by a partner")
def a_marketplace_page(world: World) -> None:
    serve_product(world, "200401", kabum_page("product_marketplace"), seller_id="98765")


@given("a Kabum listing seen in stock")
def a_listing_seen_in_stock(world: World) -> None:
    out_of_stock = kabum_page("product_out_of_stock")
    in_stock = changed(out_of_stock, '"available": false,', '"available": true,')
    in_stock = changed(changed(in_stock, "OutOfStock", "InStock"), "Esgotado", "Em estoque")
    serve_product(world, "200301", in_stock)
    world.collect(SEARCH)
    [snapshot] = world.snapshots()
    assert snapshot.stock is None


@given('its page now shows "Esgotado"')
def the_page_shows_esgotado(world: World) -> None:
    world.pages.serve(product_url("200301"), kabum_page("product_out_of_stock"))


@given("Kabum has 3 open listings")
def three_open_listings(world: World) -> None:
    for external_id in ("1", "2", "3"):
        world.pages.serve(product_url(external_id), ryzen_page(external_id))
    world.search_finds("1", "2", "3")
    world.collect(SEARCH)
    assert world.outcomes["kabum"].snapshots == 3


@given(parsers.parse("the page of the second one is damaged: {damage}"))
def the_second_page_is_damaged(world: World, damage: str) -> None:
    damaged = {
        "no embedded data": "<p>Confirme que é humano</p>",
        "a price that is missing": changed(ryzen_page("2"), PRICES, ""),
        "a title cut inside a char": changed(RYZEN, CODE_AND_NAME, '"code": 2,\n        "name": "\\ud83d AMD'),
        "a partner's name cut inside a char": partner_page_cut_inside_a_char("2"),
        "a warranty at 1x de R$ 99,90": changed(
            ryzen_page("2"), "<button>", "<p>Garantia estendida: 1x de R$ 99,90</p><button>"
        ),
    }
    world.pages.serve(product_url("2"), damaged[damage])


@given("the codes of the second one are cut inside a char")
def the_second_page_has_damaged_codes(world: World) -> None:
    page = ryzen_page("2")
    for start in ('"gtin13": "', '"mpn": "', '"@type": "Brand",\n    "name": "'):
        page = changed(page, start, start + "\\ud83d")
    page = changed(page, "</b> Ryzen 5 7600", "</b> Ryzen 5 7600\ud83d")  # the model comes from the visible text
    world.pages.serve(product_url("2"), page)


@given("every Kabum page is damaged")
def every_page_is_damaged(world: World) -> None:
    world.pages.serve(f"{SITE}/busca/{SEARCH}", "<p>Confirme que é humano</p>")


@when("Kabum is searched")
def kabum_is_searched(world: World) -> None:
    world.collect(SEARCH)
    outcome = world.outcomes["kabum"]
    assert (outcome.status, outcome.snapshots, outcome.failed_reads) == ("completed", 1, 0)


@when("Kabum is collected again")
def kabum_is_collected_again(world: World) -> None:
    world.clock.advance(timedelta(hours=3))
    world.collect()


@when("Kabum and Pichau are searched")
def both_are_searched(world: World) -> None:
    observation = ObservedListing(
        source_id=PICHAU.source_id,
        external_id="1",
        seller=Seller("pichau", "Pichau"),
        url="https://pichau.example/1",
        title="Ryzen 5 7600",
        condition=Condition.NEW,
        card_price=Money.of("1099.90"),
        pix_price=None,
        stock=None,
        seen_at=NOW,
    )
    world.pichau.answer_search(SEARCH, Ok((observation,)))
    world.collect(SEARCH, sources=("kabum", "pichau"))


@then("its snapshot has card R$ 1,099.90 and PIX R$ 989.91")
def the_snapshot_has_both_prices(world: World) -> None:
    [snapshot] = world.snapshots()
    assert (snapshot.card_price, snapshot.pix_price) == (Money.of("1099.90"), Money.of("989.91"))
    assert snapshot.seen_at == NOW


@then(parsers.parse('its EAN is "{ean}" and its MPN is "{mpn}"'))
def the_listing_has_codes(world: World, ean: str, mpn: str) -> None:
    identifiers = world.listing().identifiers
    assert (identifiers.gtin, identifiers.mpn) == (ean, mpn)


@then('its condition is new and its seller is "kabum"')
def the_listing_is_new_and_sold_by_kabum(world: World) -> None:
    assert (world.listing().condition, world.listing().seller.external_id) == (Condition.NEW, "kabum")


@then("its per-customer limit is 2")
def the_limit_is_stored(world: World) -> None:
    assert world.listing().per_customer_limit == 2


@then("a planning offer with its stock and limit provides at most 2 units")
def an_offer_provides_two_units(world: World) -> None:
    [snapshot] = world.snapshots()
    assert snapshot.card_price is not None
    offer = Offer(
        offer_id=OfferId("offer"),
        product_id=ProductId("ssd"),
        order_group=OrderGroup("kabum"),
        condition=PlanningCondition.NEW,
        unit_prices=frozendict({PaymentMethod.CARD: snapshot.card_price}),
        stock=snapshot.stock,
        per_customer_limit=world.listing().per_customer_limit,
        seen_at=snapshot.seen_at,
        expected_arrival=None,
    )
    assert offer.available_units == 2


@then("it has 2 snapshots and the last one has stock 0")
def the_last_snapshot_is_out_of_stock(world: World) -> None:
    assert [snapshot.stock for snapshot in world.snapshots()] == [None, 0]


@then("the listing is open")
def the_listing_is_open(world: World) -> None:
    assert world.listing().is_open


@then('the listing has source "kabum" and the partner\'s seller id')
def the_listing_belongs_to_the_partner(world: World) -> None:
    assert world.listing().key == ListingKey(SourceId("kabum"), "98765", "200401")


@then("only the partner's id and public name are stored")
def only_public_seller_data_is_stored(world: World) -> None:
    assert world.listing().seller == Seller("98765", "Loja Exemplo", reputation=None)


@then("the Kabum run completes with 1 failed read and 2 snapshots")
def the_run_completes_with_one_failed_read(world: World) -> None:
    outcome = world.outcomes["kabum"]
    assert (outcome.status, outcome.failed_reads, outcome.snapshots) == ("completed", 1, 2)


@then("the Kabum run completes with 0 failed reads and 3 snapshots")
def the_run_completes_without_failed_reads(world: World) -> None:
    outcome = world.outcomes["kabum"]
    assert (outcome.status, outcome.failed_reads, outcome.snapshots) == ("completed", 0, 3)


@then("the second listing keeps its earlier codes")
def the_second_listing_keeps_its_codes(world: World) -> None:
    second = world.listings.find(ListingKey(KABUM.source_id, "kabum", "2"))
    assert second is not None
    assert second.identifiers == ListingIdentifiers("0730143314442", "AMD", "Ryzen 5 7600", "100-100001015BOX")


@then("the 3 listings are open")
def the_listings_are_open(world: World) -> None:
    assert len(world.listings.open_listings_of(KABUM.source_id)) == 3


@then('the Kabum run fails as "unreadable"')
def the_kabum_run_fails(world: World) -> None:
    outcome = world.outcomes["kabum"]
    assert (outcome.status, outcome.failure_kind, outcome.snapshots) == ("failed", "unreadable", 0)


@then("the Pichau run completes with 1 snapshot")
def the_pichau_run_completes(world: World) -> None:
    outcome = world.outcomes["pichau"]
    assert (outcome.status, outcome.snapshots) == ("completed", 1)
