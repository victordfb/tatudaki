from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import Engine

from cava.app.composition_root import build_collected_offer_catalog, build_mediator
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.application.commands.collect_offers import CollectOffers
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, Seller
from cava.core.collection.domain.observation import ObservedListing
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector, InMemorySourceConnectors
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.identification.application.commands.answer_review_item import AnswerReviewItem
from cava.core.identification.application.commands.identify_product import IdentifyProduct, ListingIdentification
from cava.core.identification.application.queries.list_review_items import ListReviewItems, ReviewItemView
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.identification.infrastructure.persistence.sqlite_product_repository import SqliteProductRepository
from cava.core.planning.application.commands.create_buy_plan import CreateBuyPlan, ShoppingListLine
from cava.core.planning.application.queries.get_plan import BuyPlanView, GetPlan
from cava.core.planning.infrastructure.collected_offer_catalog import SourceShippingRate
from cava.core.planning.infrastructure.in_memory import InMemoryCashbackCatalog, InMemoryCouponCatalog
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

scenarios("review_queue.feature")

SEARCH = "peças"
MERCADO_LIVRE = Source(SourceId("mercado-livre"), "Mercado Livre")
PRODUCT = parsers.re(
    r'product "(?P<name>\w+)" is "(?P<title>[^"]+)"( with EAN "(?P<ean>\d+)")?'
    r'( with brand "(?P<brand>\w+)" and (?P<kind>MPN|model) "(?P<code>[^"]+)")?$'
)
SHOWN = parsers.re(
    r'(?P<item>MLB\d+) is shown as "(?P<title>[^"]+)"( with EAN "(?P<ean>\d+)")?'
    r'(, brand "(?P<brand>\w+)" and MPN "(?P<mpn>[^"]+)")?$'
)


@dataclass
class World:
    """Collection, identification and planning through the real mediator and database; the source follows a script."""

    database_file: Path
    clock: FakeClock = field(default_factory=lambda: FakeClock(datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)))
    source: FakeSourceConnector = field(default_factory=FakeSourceConnector)
    shown: dict[str, ObservedListing] = field(default_factory=dict)
    products: dict[str, ProductId] = field(default_factory=dict)
    identified: dict[str, ListingIdentification] = field(default_factory=dict)
    plan: BuyPlanView | None = None

    def __post_init__(self) -> None:
        self.open()

    def open(self) -> None:
        self.engine: Engine = create_database_engine(self.database_file)
        upgrade_database(self.engine)
        self.mediator: Mediator = build_mediator(
            engine=self.engine,
            clock=self.clock,
            offer_catalog=build_collected_offer_catalog(
                self.engine, [MERCADO_LIVRE], [SourceShippingRate(MERCADO_LIVRE.name, Money.zero())]
            ),
            coupon_catalog=InMemoryCouponCatalog(),
            cashback_catalog=InMemoryCashbackCatalog(),
            source_connectors=InMemorySourceConnectors({MERCADO_LIVRE: self.source}),
        )

    def listing(self, item: str) -> Listing:
        [listing] = [
            listing
            for listing in SqliteListingRepository(self.engine).open_listings_of(MERCADO_LIVRE.source_id)
            if listing.external_id == item
        ]
        return listing

    def queue(self) -> tuple[ReviewItemView, ...]:
        result = self.mediator.send(ListReviewItems())
        assert isinstance(result, Ok)
        return result.value


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    world = World(tmp_path / "cava.db")
    yield world
    world.engine.dispose()


@given(PRODUCT)
@when(PRODUCT)
def a_product(
    world: World, name: str, title: str, ean: str | None, brand: str | None, kind: str | None, code: str | None
) -> None:
    identifiers = ProductIdentifiers.from_texts(
        () if ean is None else (ean,),
        brand,
        model=code if kind == "model" else None,
        mpn=code if kind == "MPN" else None,
    )
    product = Product(ProductId.new(), title, identifiers)
    assert SqliteProductRepository(world.engine).add(product) == Ok(None)
    world.products[name] = product.product_id


@given(SHOWN)
@when(SHOWN)
def an_item_is_shown(world: World, item: str, title: str, ean: str | None, brand: str | None, mpn: str | None) -> None:
    world.shown[item] = ObservedListing(
        source_id=MERCADO_LIVRE.source_id,
        external_id=item,
        seller=Seller("77", "Loja A"),
        url=f"https://mercado-livre.example/{item}",
        title=title,
        condition=Condition.NEW,
        card_price=Money.of("499.90"),
        pix_price=None,
        stock=None,
        seen_at=world.clock.now(),
        identifiers=ListingIdentifiers(gtin=ean, brand=brand, mpn=mpn),
    )


@when("the listings are collected and identified")
def collected_and_identified(world: World) -> None:
    world.clock.advance(timedelta(hours=1))
    world.source.answer_search(SEARCH, Ok(tuple(world.shown.values())))
    collected = world.mediator.send(CollectOffers((SEARCH,), (MERCADO_LIVRE.source_id.value,)))
    assert isinstance(collected, Ok)
    assert [(run.status, run.snapshots) for run in collected.value.runs] == [("completed", len(world.shown))]
    result = world.mediator.send(IdentifyProduct())
    assert isinstance(result, Ok)
    by_id = {entry.listing_id: entry for entry in result.value.listings}
    world.identified = {item: by_id[world.listing(item).listing_id.value] for item in world.shown}


@when(parsers.re(r'a person answers "(?P<answer>[a-z]+)"( as "(?P<product>\w+)")? about (?P<item>\w+)'))
def a_person_answers(
    world: World, answer: Literal["same", "different", "new", "ignore"], product: str | None, item: str
) -> None:
    listing_id = world.listing(item).listing_id.value
    [asked] = [asked for asked in world.queue() if asked.listing_id == listing_id]
    product_id = None if product is None else world.products[product].value
    result = world.mediator.send(AnswerReviewItem(asked.item_id, answer, product_id))
    assert isinstance(result, Ok), result
    world.identified[item] = result.value


@when("the app is closed and opened again")
def the_app_restarts(world: World) -> None:
    world.engine.dispose()
    world.open()


@when(parsers.parse('a plan is made for "{product}"'))
def a_plan_is_made(world: World, product: str) -> None:
    line = ShoppingListLine("Peça", 1, (str(world.products[product].value),), extra_units_cap=0)
    created = world.mediator.send(CreateBuyPlan("Lista", (line,)))
    assert isinstance(created, Ok), created
    view = world.mediator.send(GetPlan(created.value.buy_plan_id))
    assert isinstance(view, Ok)
    world.plan = view.value


@then(parsers.parse('{item} is "{outcome}" and has no product'))
def the_item_has_no_product(world: World, item: str, outcome: str) -> None:
    entry = world.identified[item]
    assert (entry.outcome, entry.product_id, entry.basis) == (outcome, None, None)
    assert world.listing(item).product_id is None


@then(parsers.re(r'(?P<item>MLB\d+) is linked to "(?P<product>\w+)" with basis "(?P<basis>\w+)"'))
def the_item_is_linked(world: World, item: str, product: str, basis: str) -> None:
    entry, product_id = world.identified[item], world.products[product].value
    assert (entry.outcome, entry.product_id, entry.basis) == ("linked", product_id, basis)
    assert world.listing(item).product_id == str(product_id)


@then(parsers.re(r'(?P<item>MLB\d+) is linked to a new product called "(?P<name>[^"]+)" with basis "(?P<basis>\w+)"'))
def the_item_is_linked_to_a_new_product(world: World, item: str, name: str, basis: str) -> None:
    entry = world.identified[item]
    [created] = [
        product
        for product in SqliteProductRepository(world.engine).all()
        if product.product_id not in world.products.values()
    ]
    assert created.name == name
    assert (entry.outcome, entry.product_id, entry.basis) == ("linked", created.product_id.value, basis)
    assert world.listing(item).product_id == str(created.product_id.value)


@then(parsers.parse('the queue asks about {item} with the candidates "{candidates}"'))
def the_queue_asks(world: World, item: str, candidates: str) -> None:
    [asked] = world.queue()
    listing = world.listing(item)
    assert (asked.listing_id, asked.source, asked.title) == (
        listing.listing_id.value,
        "mercado-livre",
        listing.title,
    )
    names = {product_id.value: name for name, product_id in world.products.items()}
    shown = [f"{names[candidate.product_id]} by {candidate.reason}" for candidate in asked.candidates]
    assert shown == candidates.split(", ")


@then("the queue is empty")
def the_queue_is_empty(world: World) -> None:
    assert world.queue() == ()


@then("the plan buys nothing and shows 1 listing awaiting review")
def the_plan_waits(world: World) -> None:
    assert world.plan is not None
    assert world.plan.source_orders == ()
    assert [line.reason for line in world.plan.unfulfillable_lines] == ["no_offers"]
    assert world.plan.listings_awaiting_review == 1


@then(parsers.parse("the plan buys {item} and shows no listing awaiting review"))
def the_plan_buys(world: World, item: str) -> None:
    assert world.plan is not None
    bought = [planned.offer_id for order in world.plan.source_orders for planned in order.items]
    assert bought == [str(world.listing(item).listing_id.value)]
    assert world.plan.listings_awaiting_review == 0
