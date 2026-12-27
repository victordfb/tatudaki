import logging
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import Engine, inspect, text

from cava.app.composition_root import build_mediator
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.application.commands.collect_offers import CollectOffers, SourceRunOutcome
from cava.core.collection.application.ports.source_connector import SourceConnector
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition, ListingKey
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.browser.page_reader import PageReader
from cava.core.collection.infrastructure.connectors.kabum.kabum_connector import KABUM, KabumConnector
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_connector import (
    MERCADO_LIVRE,
    MercadoLivreConnector,
)
from cava.core.collection.infrastructure.connectors.pichau.pichau_connector import PICHAU, PichauConnector
from cava.core.collection.infrastructure.connectors.terabyte.terabyte_connector import TERABYTE, TerabyteConnector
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
from tests.conftest import SavedPages, kabum_page, mercado_livre_page, pichau_page, terabyte_page
from tests.mercado_livre_pages import (
    ITEM_URL,
    PRODUCT,
    PRODUCT_URL,
    SELLERS_TWO,
    SELLERS_URL,
    SITE,
    item_page,
    offer,
    sellers_page,
    state_of,
    with_state,
)

scenarios("mercado_livre.feature")

NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
SEARCH = "ryzen"
SEARCH_URL = f"https://lista.mercadolivre.com.br/{SEARCH}"
SOURCE = MERCADO_LIVRE.source_id.value
PRODUCT_ID = ProductId("ryzen-5-7600")
ABC, XYZ = ("1001", "MLB4000000001"), ("1002", "MLB4000000002")
PRIVATE_MARKERS = ("CIDADE-X", "11-99999-0000", "loja@example.com", "VENDAS-987")


class FreshConnectors:
    """Like the real `SourceConnectors`, it gives a new connector for each run."""

    def __init__(self, pages: PageReader, connectors: Mapping[Source, Callable[[PageReader], SourceConnector]]) -> None:
        self._pages = pages
        self._connectors = connectors

    def sources(self) -> tuple[Source, ...]:
        return tuple(self._connectors)

    @contextmanager
    def open(self, source_id: SourceId) -> Iterator[SourceConnector]:
        yield next(build(self._pages) for source, build in self._connectors.items() if source.source_id == source_id)


@dataclass
class World:
    """`CollectOffers` through the real mediator, database and connectors, over saved pages."""

    engine: Engine
    clock: FakeClock
    pages: SavedPages
    mediator: Mediator
    outcomes: dict[str, SourceRunOutcome] = field(default_factory=dict)

    @property
    def listings(self) -> SqliteListingRepository:
        return SqliteListingRepository(self.engine)

    def search_finds(self, *urls: str) -> None:
        self.pages.serve(SEARCH_URL, "<main>" + "".join(f'<a href="{url}">x</a>' for url in urls) + "</main>")

    def has_product(self, sellers_html: str) -> None:
        self.search_finds(PRODUCT_URL)
        self.pages.serve(PRODUCT_URL, PRODUCT)
        self.pages.serve(SELLERS_URL, sellers_html)

    def collect(self, *searches: str, sources: tuple[str, ...] = (SOURCE,)) -> None:
        self.clock.advance(timedelta(hours=3))
        self.pages.loaded_at = self.clock.now()
        self.pages.reads.clear()
        result = self.mediator.send(CollectOffers(searches, sources))
        assert isinstance(result, Ok)
        self.outcomes = {outcome.source: outcome for outcome in result.value.runs}

    @property
    def outcome(self) -> SourceRunOutcome:
        return self.outcomes[SOURCE]

    def open_listings(self) -> tuple[Listing, ...]:
        return self.listings.open_listings_of(MERCADO_LIVRE.source_id)

    def listing(self, seller: str, item: str) -> Listing:
        listing = self.listings.find(ListingKey(MERCADO_LIVRE.source_id, seller, item))
        assert listing is not None
        return listing

    def snapshots(self, listing: Listing) -> tuple[PriceSnapshot, ...]:
        return self.listings.snapshots_of(listing.listing_id)

    def planning_offers(self) -> list[Offer]:
        """What #20 will build from the stored data."""
        offers = []
        for listing in self.open_listings():
            snapshot = self.snapshots(listing)[-1]
            shown = {PaymentMethod.CARD: snapshot.card_price, PaymentMethod.PIX: snapshot.pix_price}
            offers.append(
                Offer(
                    offer_id=OfferId(listing.external_id),
                    product_id=PRODUCT_ID,
                    order_group=OrderGroup(MERCADO_LIVRE.name, listing.seller.public_name),
                    condition=PlanningCondition(listing.condition.value),
                    unit_prices=frozendict({method: price for method, price in shown.items() if price is not None}),
                    stock=snapshot.stock,
                    per_customer_limit=listing.per_customer_limit,
                    seen_at=snapshot.seen_at,
                    expected_arrival=None,
                )
            )
        return offers

    def plan_problem(self, *, used_allowed: bool) -> PlanProblem:
        line = Line(1, "Ryzen", Quantity(1), (PRODUCT_ID,), used_allowed=used_allowed, refs=())
        offers = self.planning_offers()
        shipping = [ShippingRule(offer.order_group, Money.zero()) for offer in offers]
        problem = PlanProblem.build([line], offers, shipping, planned_at=self.clock.now())
        assert isinstance(problem, Ok)
        return problem.value


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    clock, pages = FakeClock(NOW), SavedPages()
    connectors: dict[Source, Callable[[PageReader], SourceConnector]] = {
        KABUM: KabumConnector,
        PICHAU: PichauConnector,
        TERABYTE: TerabyteConnector,
        MERCADO_LIVRE: MercadoLivreConnector,
    }
    mediator = build_mediator(
        engine=engine,
        clock=clock,
        offer_catalog=InMemoryOfferCatalog((), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=FreshConnectors(pages, connectors),
    )
    yield World(engine, clock, pages, mediator)
    engine.dispose()


def two_sellers_with(change: Callable[[list[dict[str, object]]], object]) -> str:
    """The saved page of "ABC" and "XYZ" after a change of its offers."""
    state = state_of(SELLERS_TWO)
    results = state["initialState"]["sellers"]["results"]
    change(results)
    state["initialState"]["sellers"]["paging"]["total"] = len(results)
    return with_state(SELLERS_TWO, state)


@given('"Ryzen 5 7600" is sold on Mercado Livre by "ABC" at R$ 1,020.00 and by "XYZ" at R$ 1,035.00')
def the_two_sellers(world: World) -> None:
    world.has_product(SELLERS_TWO)


@given("a product whose only offer does not state its condition")
def the_unknown_condition(world: World) -> None:
    world.has_product(mercado_livre_page("sellers_unknown_condition"))


@given("a product with 9 new offers out of price order and a cheaper used one")
def the_nine_new_offers(world: World) -> None:
    world.has_product(mercado_livre_page("sellers_nine_new"))


@given("a search that finds the same item in the catalog and on its own page")
def the_same_item_twice(world: World) -> None:
    world.has_product(sellers_page(offer(4300000001)))
    world.pages.serve(ITEM_URL, item_page(offer(4300000001, status="active")))
    world.search_finds(PRODUCT_URL, ITEM_URL)


@given('the listings of "ABC" and "XYZ" are open')
def the_two_listings_are_open(world: World) -> None:
    world.has_product(SELLERS_TWO)
    world.collect(SEARCH)
    assert world.outcome.snapshots == 2


@given('"XYZ" no longer offers the product')
def xyz_leaves(world: World) -> None:
    world.pages.serve(SELLERS_URL, two_sellers_with(lambda offers: offers.pop()))


@given('the item of "XYZ" now belongs to "NEW"')
def the_item_moves(world: World) -> None:
    world.pages.serve(
        SELLERS_URL, two_sellers_with(lambda offers: offers[1].update(seller={"id": 9, "nickname": "NEW"}))
    )


@given("a product with 5 open listings")
def five_open_listings(world: World) -> None:
    world.has_product(sellers_page(*(offer(number) for number in range(1, 6))))
    world.collect(SEARCH)
    assert len(world.open_listings()) == 5


@given("five new sellers are now cheaper than all of them")
def five_cheaper_sellers(world: World) -> None:
    cheaper = [offer(number, 500) for number in range(6, 11)]
    world.pages.serve(SELLERS_URL, sellers_page(*(offer(number) for number in range(1, 6)), *cheaper))


@given("another product with 1 open listing")
def another_product(world: World) -> None:
    has_simple_products(world, 6)
    world.collect(SEARCH)
    assert len(world.open_listings()) == 6


@given("the sellers page of the first product is damaged")
def the_first_page_is_damaged(world: World) -> None:
    world.pages.serve(SELLERS_URL, "<p>x</p>")


@given("4 products with 1 open listing each")
def four_products(world: World) -> None:
    has_simple_products(world, 1, 2, 3, 4)
    world.collect(SEARCH)
    assert len(world.open_listings()) == 4


@given("the sellers pages of the first 3 are damaged")
def three_damaged_pages(world: World) -> None:
    for number in (1, 2, 3):
        world.pages.serve(f"{SITE}/p/MLB{number}/s", "<p>x</p>")


@given("sellers whose data also has a city, contacts and a sales history")
def sellers_with_private_data(world: World) -> None:
    city, phone, email, sales = PRIVATE_MARKERS

    def add_private_data(offers: list[dict[str, object]]) -> None:
        for data in offers:
            seller = data["seller"]
            assert isinstance(seller, dict)
            seller |= {"address": {"city": city}, "phone": phone, "email": email}
            seller["reputation"] |= {"transactions": {"history": sales}}
        # An unreadable offer is logged, and its seller data must not be.
        offers.append(offers[0] | {"item_id": "MLB5", "available_quantity": -1})

    world.has_product(two_sellers_with(add_private_data))


@given("Mercado Livre answers every address with a human check")
def every_address_is_a_human_check(world: World) -> None:
    final_url = f"{SITE}/gz/account-verification"
    world.pages.serve(SEARCH_URL, mercado_livre_page("verification"), final_url=final_url)


def has_simple_products(world: World, *numbers: int) -> None:
    """Catalog products `MLB<number>`, each with the one offer `MLB<number>`."""
    world.search_finds(*(f"{SITE}/p/MLB{number}" for number in numbers))
    for number in numbers:
        world.pages.serve(f"{SITE}/p/MLB{number}", PRODUCT)
        world.pages.serve(f"{SITE}/p/MLB{number}/s", sellers_page(offer(number)))


@when("Mercado Livre is searched")
def mercado_livre_is_searched(world: World) -> None:
    world.collect(SEARCH)
    assert (world.outcome.status, world.outcome.failed_reads) == ("completed", 0)


@when("Mercado Livre is collected again")
def mercado_livre_is_collected_again(world: World) -> None:
    world.collect()


@when('"XYZ" offers the product again and Mercado Livre is searched')
def xyz_comes_back(world: World) -> None:
    world.pages.serve(SELLERS_URL, SELLERS_TWO)
    world.collect(SEARCH)


@when("Mercado Livre is searched and then collected again")
def searched_and_collected(world: World, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    world.collect(SEARCH)
    world.collect()
    assert (world.outcome.status, world.outcome.snapshots) == ("completed", 2)


@when("Kabum, Pichau, Terabyte and Mercado Livre are searched")
def all_are_searched(world: World) -> None:
    kabum = "https://www.kabum.com.br/produto/520369/exemplo"
    pichau = "https://www.pichau.com.br/processador-amd-ryzen-5-7600"
    terabyte = "https://www.terabyteshop.com.br/produto/21621/exemplo"
    pages = world.pages
    pages.serve(f"https://www.kabum.com.br/busca/{SEARCH}", f'<main><a href="{kabum}">x</a></main>')
    pages.serve(kabum, kabum_page("product_ryzen_5_7600"))
    pichau_link = f'<main><a data-cy="list-product" href="{pichau}">x</a></main>'
    pages.serve(f"https://www.pichau.com.br/search?q={SEARCH}", pichau_link)
    pages.serve(pichau, pichau_page("product_ryzen_5_7600"))
    pages.serve(f"https://www.terabyteshop.com.br/busca?str={SEARCH}", f'<main><a href="{terabyte}">x</a></main>')
    pages.serve(terabyte, terabyte_page("product_ryzen_5_7600"))
    world.collect(SEARCH, sources=(SOURCE, "kabum", "pichau", "terabyte"))


@then("there are 2 open listings, one per seller, with one snapshot each")
def two_open_listings(world: World) -> None:
    listings = world.open_listings()
    assert [listing.seller.public_name for listing in listings] == ["ABC", "XYZ"]
    assert [len(world.snapshots(listing)) for listing in listings] == [1, 1]


@then(parsers.parse('"ABC" has the card price {abc} and "XYZ" has the card price {xyz}'))
def the_card_prices(world: World, abc: str, xyz: str) -> None:
    for (seller, item), price in ((ABC, abc), (XYZ, xyz)):
        [snapshot] = world.snapshots(world.listing(seller, item))
        assert (snapshot.card_price, snapshot.pix_price) == (Money.of(price), None)


@then(parsers.parse('their planning offers belong to the order groups "{first}" and "{second}"'))
def the_order_groups(world: World, first: str, second: str) -> None:
    offers = world.plan_problem(used_allowed=False).offers
    assert {offer.order_group.display_name for offer in offers} == {first, second}


@then('its listing has the condition "unknown"')
def the_condition_is_unknown(world: World) -> None:
    [listing] = world.open_listings()
    assert listing.condition is Condition.UNKNOWN


@then("its planning offer serves a line that allows used items and not a line for new items only")
def the_offer_serves_only_used(world: World) -> None:
    assert len(world.plan_problem(used_allowed=True).offers) == 1
    new_only = world.plan_problem(used_allowed=False)
    assert new_only.offers == ()
    assert len(new_only.unfulfillable_lines) == 1


@then("the listings collected cost 1010.00, 1020.00, 1030.00, 1040.00 and 1050.00")
def the_five_cheapest(world: World) -> None:
    listings = world.open_listings()
    prices = [snapshot.card_price for listing in listings for snapshot in world.snapshots(listing)]
    assert prices == [Money.of(price) for price in ("1010", "1020", "1030", "1040", "1050")]
    assert {listing.condition for listing in listings} == {Condition.NEW}


@then("there is 1 open listing, with 1 snapshot")
def one_listing(world: World) -> None:
    [listing] = world.open_listings()
    assert len(world.snapshots(listing)) == 1


@then('the listing of "XYZ" is closed and keeps its snapshot')
def xyz_is_closed(world: World) -> None:
    listing = world.listing(*XYZ)
    assert not listing.is_open
    assert len(world.snapshots(listing)) == 1
    assert world.outcome.closed_listings == 1


@then('the listing of "ABC" is open with 2 snapshots')
def abc_is_open(world: World) -> None:
    listing = world.listing(*ABC)
    assert listing.is_open
    assert len(world.snapshots(listing)) == 2


@then('the listing of "XYZ" is open again, with 2 snapshots')
def xyz_is_open_again(world: World) -> None:
    listing = world.listing(*XYZ)
    assert listing.is_open
    assert len(world.snapshots(listing)) == 2


@then('the same item is an open listing of "NEW"')
def the_item_has_a_new_seller(world: World) -> None:
    listing = world.listing("9", XYZ[1])
    assert (listing.is_open, listing.seller.public_name) == (True, "NEW")


@then(parsers.re(r"the run completes with (?P<snapshots>\d+) snapshots? and (?P<failed>\d+) failed reads"))
def the_run_completes(world: World, snapshots: str, failed: str) -> None:
    outcome = world.outcome
    assert (outcome.status, outcome.snapshots, outcome.failed_reads) == ("completed", int(snapshots), int(failed))


@then("the sellers page was read once")
def the_sellers_page_was_read_once(world: World) -> None:
    assert world.pages.reads.count(SELLERS_URL) == 1


@then("all 6 listings are still open")
def all_are_open(world: World) -> None:
    assert len(world.open_listings()) == 6


@then(parsers.re(r'the run fails as "(?P<kind>\w+)" with (?P<failed>\d) failed reads?'))
def the_run_fails(world: World, kind: str, failed: str) -> None:
    outcome = world.outcome
    assert (outcome.status, outcome.failure_kind, outcome.failed_reads) == ("failed", kind, int(failed))


@then("the fourth sellers page was not read")
def the_fourth_was_not_read(world: World) -> None:
    assert f"{SITE}/p/MLB4/s" not in world.pages.reads


@then("the database has the id, the name and the reputation of each seller")
def the_sellers_table(world: World) -> None:
    assert [column["name"] for column in inspect(world.engine).get_columns("sellers")] == [
        "source_id",
        "external_id",
        "public_name",
        "reputation",
    ]
    with world.engine.connect() as connection:
        rows = connection.execute(text("SELECT * FROM sellers ORDER BY external_id")).all()
    assert [tuple(row) for row in rows] == [(SOURCE, "1001", "ABC", "platinum"), (SOURCE, "1002", "XYZ", "gold")]


@then("the other seller data is in no table and no log")
def no_private_data(world: World, caplog: pytest.LogCaptureFixture) -> None:
    with world.engine.connect() as connection:
        tables = inspect(world.engine).get_table_names()
        stored = "".join(str(connection.execute(text(f'SELECT * FROM "{table}"')).all()) for table in tables)
    assert "ABC" in stored
    assert "unreadable offers" in caplog.text
    for marker in PRIVATE_MARKERS:
        assert marker not in stored
        assert marker not in caplog.text


@then("the other three runs complete with 1 snapshot each")
def the_others_complete(world: World) -> None:
    others = [world.outcomes[source] for source in ("kabum", "pichau", "terabyte")]
    assert [(outcome.status, outcome.snapshots) for outcome in others] == [("completed", 1)] * 3
