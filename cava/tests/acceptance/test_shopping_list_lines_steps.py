from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import Engine, text

from cava.app.composition_root import build_collected_offer_catalog, build_mediator
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.application.commands.collect_offers import CollectOffers
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, Seller
from cava.core.collection.domain.observation import ObservedListing
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector, InMemorySourceConnectors
from cava.core.identification.application.commands.identify_product import IdentifyProduct
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import Gtin, ProductIdentifiers
from cava.core.identification.infrastructure.persistence.sqlite_product_repository import SqliteProductRepository
from cava.core.monitoring.infrastructure.persistence.sqlite_watched_product_repository import (
    SqliteWatchedProductRepository,
)
from cava.core.planning.application.commands.create_buy_plan import (
    BuyPlanCreated,
    CreateBuyPlan,
    CreateBuyPlanError,
    InvalidShoppingList,
    ItemIdentifiers,
    LineResolution,
    ShoppingListLine,
)
from cava.core.planning.application.queries.get_plan import BuyPlanView, GetPlan, UnfulfillableLineView
from cava.core.planning.application.queries.list_plans import ListPlans
from cava.core.planning.application.queries.read_shopping_list import ReadShoppingList
from cava.core.planning.infrastructure.collected_offer_catalog import SourceShippingRate
from cava.core.planning.infrastructure.in_memory import InMemoryCashbackCatalog, InMemoryCouponCatalog
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import Mediator, NoHandlerRegistered
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result

scenarios("shopping_list_lines.feature")

SEARCH = "peças"
KABUM = Source(SourceId("kabum"), "Kabum")
COLUMNS = ("qty", "EAN", "MPN", "brand", "model", "alternatives", "used_allowed")


@dataclass
class World:
    """Collection, identification, monitoring and planning through the real mediator and database."""

    database_file: Path
    clock: FakeClock = field(default_factory=lambda: FakeClock(datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)))
    connector: FakeSourceConnector = field(default_factory=FakeSourceConnector)
    products: dict[str, Product] = field(default_factory=dict)
    offered: dict[str, tuple[str, Money]] = field(default_factory=dict)  # by external id: the EAN and the price
    result: Result[BuyPlanCreated, CreateBuyPlanError | NoHandlerRegistered] | None = None
    first_view: BuyPlanView | None = None
    created: Product | None = None
    problems: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        self.open()

    def open(self) -> None:
        self.engine: Engine = create_database_engine(self.database_file)
        upgrade_database(self.engine)
        self.mediator: Mediator = build_mediator(
            engine=self.engine,
            clock=self.clock,
            offer_catalog=build_collected_offer_catalog(
                self.engine, [KABUM], [SourceShippingRate("Kabum", Money.zero())]
            ),
            coupon_catalog=InMemoryCouponCatalog(),
            cashback_catalog=InMemoryCashbackCatalog(),
            source_connectors=InMemorySourceConnectors({KABUM: self.connector}),
        )

    def add_product(self, name: str, identifiers: ProductIdentifiers) -> None:
        self.products[name] = Product(ProductId.new(), name, identifiers)
        assert SqliteProductRepository(self.engine).add(self.products[name]) == Ok(None)

    def collect(self) -> None:
        self.clock.advance(timedelta(minutes=10))
        observations = tuple(
            ObservedListing(
                source_id=KABUM.source_id,
                external_id=external_id,
                seller=Seller("kabum", "Kabum"),
                url=f"https://kabum.example/{external_id}",
                title=external_id,
                condition=Condition.NEW,
                card_price=price,
                pix_price=None,
                stock=None,
                seen_at=self.clock.now(),
                identifiers=ListingIdentifiers(gtin=ean),
            )
            for external_id, (ean, price) in self.offered.items()
        )
        self.connector.answer_search(SEARCH, Ok(observations))
        assert isinstance(self.mediator.send(CollectOffers((SEARCH,))), Ok)
        assert isinstance(self.mediator.send(IdentifyProduct()), Ok)

    def plan(self, rows: list[list[str]]) -> None:
        """Pastes the rows as text, so that the reader and the planning run as one."""
        header, *cells = rows
        assert set(header) <= set(COLUMNS)
        records = [dict(zip(header, row, strict=True)) for row in cells]
        pasted = "\n".join(
            [";".join(COLUMNS), *(";".join(record.get(column, "") for column in COLUMNS) for record in records)]
        )
        read = self.mediator.send(ReadShoppingList(pasted))
        assert isinstance(read, Ok), read
        self.result = self.mediator.send(CreateBuyPlan("Lista", read.value.lines))

    def planned(self) -> BuyPlanCreated:
        assert isinstance(self.result, Ok), self.result
        return self.result.value

    def view(self) -> BuyPlanView:
        found = self.mediator.send(GetPlan(self.planned().buy_plan_id))
        assert isinstance(found, Ok)
        return found.value

    def unfulfillable_line(self, line_number: int) -> UnfulfillableLineView:
        [line] = [line for line in self.view().unfulfillable_lines if line.line_number == line_number]
        return line

    def resolution(self, line_number: int) -> LineResolution:
        [resolution] = [each for each in self.planned().line_resolutions if each.line_number == line_number]
        return resolution

    def watched_ids(self) -> set[UUID]:
        return {product.product_id for product in SqliteWatchedProductRepository(self.engine).list_all()}

    def rows_in(self, table: str) -> int:
        with self.engine.connect() as connection:
            return int(connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    world = World(tmp_path / "cava.db")
    yield world
    world.engine.dispose()


@given(parsers.parse('no product has EAN "{ean}"'))
def no_product_has(world: World, ean: str) -> None:
    gtin = Gtin.parse(ean)
    assert gtin is None or SqliteProductRepository(world.engine).find_by_gtin(gtin) is None


@given(parsers.parse('product "{name}" has EAN "{ean}" and is offered at {price}'))
def product_with_an_offer(world: World, name: str, ean: str, price: str) -> None:
    world.add_product(name, ProductIdentifiers.from_texts((ean,)))
    world.offered[name] = (ean, Money.of(price))
    world.collect()


@given(parsers.parse('product "{name}" has brand "{brand}" and MPN "{mpn}"'))
def product_with_an_mpn(world: World, name: str, brand: str, mpn: str) -> None:
    world.add_product(name, ProductIdentifiers.from_texts(brand=brand, mpn=mpn))


@given(parsers.parse('a listing with EAN "{ean}" that no product has is offered at {price}'))
def an_unmatched_listing(world: World, ean: str, price: str) -> None:
    world.offered["unmatched"] = (ean, Money.of(price))
    world.collect()
    assert world.rows_in("products") == 0


@when("a list with this row is planned")
@when("a list with these rows is planned")
def a_list_is_planned(world: World, datatable: list[list[str]]) -> None:
    world.plan(datatable)


@when("the app is closed and opened again")
def the_app_restarts(world: World) -> None:
    world.engine.dispose()
    world.open()


@when(parsers.parse('the listing of "{name}" shows the EAN of "{other}" and is identified again'))
def the_listing_is_relinked(world: World, name: str, other: str) -> None:
    world.first_view = world.view()
    world.offered[name] = (world.offered[other][0], world.offered[name][1])
    world.collect()


@when("this text is read")
def a_text_is_read(world: World, docstring: str) -> None:
    read = world.mediator.send(ReadShoppingList(docstring))
    assert isinstance(read, Err)
    assert not isinstance(read.error, NoHandlerRegistered)
    world.problems = read.error.problems


@when(parsers.parse('a list with a blank name and the unknown EAN "{ean}" is sent'))
def a_blank_name_is_sent(world: World, ean: str) -> None:
    line = ShoppingListLine("GPU", 1, accepted_items=(ItemIdentifiers(ean=ean),))
    world.result = world.mediator.send(CreateBuyPlan(" ", (line,)))


def the_created_product(world: World, name: str) -> Product:
    [product_id] = world.resolution(1).created_products
    product = SqliteProductRepository(world.engine).get(ProductId(UUID(product_id)))
    assert product is not None
    assert product.name == name
    assert world.rows_in("products") == 1
    world.created = product
    return product


@then(parsers.parse('the product "{name}" is created with EAN "{ean}"'))
def created_with_an_ean(world: World, name: str, ean: str) -> None:
    assert the_created_product(world, name).identifiers.gtins == {Gtin.parse(ean)}


@then(parsers.parse('the product "{name}" is created without an EAN'))
def created_without_an_ean(world: World, name: str) -> None:
    assert the_created_product(world, name).identifiers.gtins == frozenset()


@then("it is watched")
def it_is_watched(world: World) -> None:
    assert world.created is not None
    assert world.watched_ids() == {world.created.product_id.value}


@then(parsers.parse('only "{name}" is watched'))
def only_one_is_watched(world: World, name: str) -> None:
    assert world.watched_ids() == {world.products[name].product_id.value}


@then("nothing is watched")
def nothing_is_watched(world: World) -> None:
    assert world.watched_ids() == set()


@then(parsers.parse('line {number:d} is unfulfillable because of "{reason}"'))
def unfulfillable_because_of(world: World, number: int, reason: str) -> None:
    assert world.unfulfillable_line(number).reason == reason


@then(parsers.parse('line {number:d} reports the ignored code "{code}"'))
def an_ignored_code(world: World, number: int, code: str) -> None:
    assert world.resolution(number).ignored_codes == (code,)


@then(parsers.parse('line {number:d} is reported as "{description}"'))
def reported_as(world: World, number: int, description: str) -> None:
    assert world.unfulfillable_line(number).description == description


@then(parsers.parse('the detail of line {number:d} names "{first}" and "{second}"'))
def the_detail_names_both(world: World, number: int, first: str, second: str) -> None:
    detail = world.resolution(number).rejection_detail
    assert detail is not None
    assert first in detail
    assert second in detail


@then(parsers.parse('line {number:d} accepts "{names}"'))
def the_line_accepts(world: World, number: int, names: str) -> None:
    expected = tuple(str(world.products[name].product_id.value) for name in names.split(", "))
    assert world.resolution(number).accepted_products == expected


@then(parsers.re(r'the plan buys (?P<units>\d+) "(?P<name>\w+)" for line (?P<number>\d+) and is (?P<state>\w+)'))
def the_plan_buys(world: World, units: str, name: str, number: str, state: str) -> None:
    view = world.view()
    bought = [
        (item.line_number, item.product_id, item.quantity, item.unit_price)
        for order in view.source_orders
        for item in order.items
    ]
    product_id = str(world.products[name].product_id.value)
    assert bought == [(int(number), product_id, int(units), world.offered[name][1])]
    assert view.is_complete is (state == "complete")


@then(parsers.parse("the plan costs {total} and is complete"))
def the_plan_costs(world: World, total: str) -> None:
    view = world.view()
    assert (view.real_total, view.is_complete) == (Money.of(total), True)


@then("the plan has no orders and is listed as incomplete")
def an_empty_incomplete_plan(world: World) -> None:
    assert world.view().source_orders == ()
    plans = world.mediator.send(ListPlans())
    assert isinstance(plans, Ok)
    assert [(plan.source_order_count, plan.is_complete) for plan in plans.value] == [(0, False)]


@then("there is 1 product")
def one_product(world: World) -> None:
    assert world.rows_in("products") == 1


@then("the saved plan is unchanged")
def the_saved_plan_is_unchanged(world: World) -> None:
    assert world.first_view is not None
    assert world.first_view.is_complete
    assert world.view() == world.first_view


@then(parsers.parse('the list is refused with problems in rows "{rows}"'))
def refused_with_rows(world: World, rows: str) -> None:
    assert [problem.split(":")[0] for problem in world.problems] == [f"row {row}" for row in rows.split(", ")]


@then("the request is refused as an invalid shopping list")
def refused_as_invalid(world: World) -> None:
    assert world.result == Err(InvalidShoppingList(("the shopping list name is blank",)))


@then("nothing is created, watched or saved")
def nothing_happened(world: World) -> None:
    tables = ("products", "watched_products", "shopping_lists", "buy_plans")
    assert [world.rows_in(table) for table in tables] == [0, 0, 0, 0]
