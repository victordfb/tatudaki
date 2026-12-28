import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from uuid import UUID

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import Engine, text

from cava.app.composition_root import build_collected_offer_catalog, build_mediator, build_shipping_quoter
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.application.commands.collect_offers import CollectOffers, SourceRunOutcome
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, ListingKey, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.shipping import BasketItem, Cep, ShippingQuote
from cava.core.collection.domain.shipping_quote_validity import BasketKey, StoredShippingQuote
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector, InMemorySourceConnectors, RefreshAnswer
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.collection.infrastructure.persistence.sqlite_shipping_quote_repository import (
    SqliteShippingQuoteRepository,
)
from cava.core.identification.application.commands.identify_product import IdentifyProduct
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.identification.infrastructure.persistence.sqlite_product_repository import SqliteProductRepository
from cava.core.planning.application.commands.create_buy_plan import (
    BuyPlanCreated,
    CreateBuyPlan,
    CreateBuyPlanError,
    MissingShippingFees,
    ShoppingListLine,
)
from cava.core.planning.application.queries.get_plan import BuyPlanView, GetPlan
from cava.core.planning.domain.offer import FeeCharge
from cava.core.planning.domain.source_shipping import SourceShippingEstimate, SourceShippingRate
from cava.core.planning.infrastructure.in_memory import InMemoryCashbackCatalog, InMemoryCouponCatalog
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import Mediator, NoHandlerRegistered
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result

scenarios("collected_offers.feature", "shipping.feature", "shipping_quotes.feature")

SEARCH = "peças"
SOURCES = {
    name: Source(SourceId(name.lower().replace(" ", "-")), name)
    for name in ("Kabum", "Pichau", "Terabyte", "Mercado Livre")
}
EANS = ("0730143314442", "4006381333931", "5901234123457")
UNKNOWN_EAN = "9780201379624"
AT = r"(?P<at>\d{4}-\d\d-\d\d \d\d:\d\d)"
NO_FEE = Money.zero()


@dataclass
class World:
    """Collection, identification and planning through the real mediator and database; the sources follow a script."""

    database_file: Path
    clock: FakeClock = field(default_factory=lambda: FakeClock(datetime(2026, 12, 19, 8, 0, tzinfo=BUSINESS_TIME_ZONE)))
    fakes: dict[str, FakeSourceConnector] = field(
        default_factory=lambda: {name: FakeSourceConnector() for name in SOURCES}
    )
    rates: dict[str, SourceShippingRate] = field(
        default_factory=lambda: {name: SourceShippingRate(name, NO_FEE) for name in SOURCES}
    )
    estimates: dict[str, SourceShippingEstimate] = field(default_factory=dict)
    products: dict[str, tuple[ProductId, str]] = field(default_factory=dict)  # by name: the id and the EAN
    workshop_cep: Cep = field(default_factory=lambda: Cep("70000001"))
    runs: tuple[SourceRunOutcome, ...] = ()
    result: Result[BuyPlanCreated, CreateBuyPlanError | NoHandlerRegistered] | None = None
    _open: tuple[Engine, Mediator] | None = None

    @property
    def engine(self) -> Engine:
        return self._opened()[0]

    @property
    def mediator(self) -> Mediator:
        return self._opened()[1]

    def _opened(self) -> tuple[Engine, Mediator]:
        """Opened on first use, so that a scenario can first say what shipping costs."""
        if self._open is None:
            engine = create_database_engine(self.database_file)
            upgrade_database(engine)
            catalog = build_collected_offer_catalog(
                engine, SOURCES.values(), self.rates.values(), self.estimates.values()
            )
            connectors = InMemorySourceConnectors({source: self.fakes[name] for name, source in SOURCES.items()})
            mediator = build_mediator(
                engine=engine,
                clock=self.clock,
                offer_catalog=catalog,
                coupon_catalog=InMemoryCouponCatalog(),
                cashback_catalog=InMemoryCashbackCatalog(),
                source_connectors=connectors,
                shipping_quoter=build_shipping_quoter(engine, connectors, self.workshop_cep, self.clock),
            )
            self._open = engine, mediator
        return self._open

    def close(self) -> None:
        if self._open is not None:
            self._open[0].dispose()
            self._open = None

    def collect(self, at: datetime, *names: str) -> None:
        self.clock.set(at)
        sources = tuple(SOURCES[name].source_id.value for name in names)
        collected = self.mediator.send(CollectOffers((SEARCH,), sources))
        assert isinstance(collected, Ok)
        self.runs = collected.value.runs
        assert isinstance(self.mediator.send(IdentifyProduct()), Ok)

    def refresh_answers(self, name: str, answer: RefreshAnswer) -> None:
        """What every open listing of the source answers when its page is read again."""
        for listing in SqliteListingRepository(self.engine).open_listings_of(SOURCES[name].source_id):
            self.fakes[name].answer_refresh(listing.key, answer)

    def listing_of(self, source: str, title: str) -> Listing:
        [listing] = [
            listing
            for listing in SqliteListingRepository(self.engine).open_listings_of(SOURCES[source].source_id)
            if listing.title == title
        ]
        return listing

    def basket_of(self, source: str, title: str, units: int) -> tuple[BasketItem, ...]:
        listing = self.listing_of(source, title)
        return (BasketItem(listing.key, units, listing.url),)

    def view(self) -> BuyPlanView:
        assert isinstance(self.result, Ok), self.result
        found = self.mediator.send(GetPlan(self.result.value.buy_plan_id))
        assert isinstance(found, Ok)
        return found.value

    def rows_in(self, table: str) -> int:
        with self.engine.connect() as connection:
            return int(connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    world = World(tmp_path / "cava.db")
    yield world
    world.close()


def instant(at: str) -> datetime:
    return datetime.strptime(at, "%Y-%m-%d %H:%M").replace(tzinfo=BUSINESS_TIME_ZONE)


def records_of(datatable: list[list[str]]) -> list[dict[str, str]]:
    header, *rows = datatable
    return [dict(zip(header, row, strict=True)) for row in rows]


def mpn_of(name: str) -> str:
    return re.sub(r"\W", "-", name)


@given(parsers.parse('products "{names}"'))
def products(world: World, names: str) -> None:
    """They are stored at the first collection, because opening the database fixes the shipping rates."""
    for name, ean in zip(names.split(", "), EANS, strict=False):
        world.products[name] = (ProductId.new(), ean)


@given(parsers.re(r"shipping costs (?P<fee>[\d.]+) at (?P<source>[\w ]+?)(, free from (?P<threshold>[\d.]+))?$"))
def shipping_costs(world: World, fee: str, source: str, threshold: str | None) -> None:
    free_from = None if threshold is None else Money.of(threshold)
    world.rates[source] = SourceShippingRate(source, Money.of(fee), free_from)


@given(
    parsers.re(r"shipping costs (?P<fee>[\d.]+) per item at (?P<source>[\w ]+?)(, free from (?P<threshold>[\d.]+))?$")
)
def shipping_costs_per_item(world: World, fee: str, source: str, threshold: str | None) -> None:
    free_from = None if threshold is None else Money.of(threshold)
    world.rates[source] = SourceShippingRate(source, Money.of(fee), free_from, FeeCharge.PER_ITEM)


@given(
    parsers.re(
        r"(?P<source>[\w ]+?) estimates shipping at (?P<fee>[\d.]+) with (?P<handling>\d+) business days of handling "
        r"and (?P<shipping>\d+) of shipping$"
    )
)
def shipping_estimate(world: World, source: str, fee: str, handling: str, shipping: str) -> None:
    world.estimates[source] = SourceShippingEstimate(source, Money.of(fee), int(handling), int(shipping))


@given(parsers.parse("{source} has no shipping rate"))
def no_shipping_rate(world: World, source: str) -> None:
    del world.rates[source]


def store_products(world: World) -> None:
    repository = SqliteProductRepository(world.engine)
    for name, (product_id, ean) in world.products.items():
        if repository.get(product_id) is None:
            identifiers = ProductIdentifiers.from_texts((ean,), "Marca", mpn=mpn_of(name))
            assert repository.add(Product(product_id, name, identifiers)) == Ok(None)


def observed(world: World, row: dict[str, str], at: datetime) -> ObservedListing:
    source = SOURCES[row["source"]]
    seller = Seller(source.source_id.value, f"{source.name}!")
    if name := row.get("seller"):
        # "Loja X (123)" is the seller 123 with the public name "Loja X".
        public_name, _, seller_id = name.rstrip(")").partition(" (")
        seller = Seller(seller_id or name.lower().replace(" ", "-"), public_name)
    ean = UNKNOWN_EAN if row["shows"] == "unknown" else world.products[row["shows"]][1]
    mpn = mpn_of(row["MPN of"]) if row.get("MPN of") else None
    prices = [Money.of(row[kind]) if row.get(kind) else None for kind in ("card", "pix")]
    stock, limit = (int(row[kind]) if row.get(kind) else None for kind in ("stock", "limit"))
    return ObservedListing(
        source_id=source.source_id,
        external_id=ean,
        seller=seller,
        url=f"https://{source.source_id.value}.example/{ean}",
        title=row["shows"],
        condition=Condition.NEW,
        card_price=prices[0],
        pix_price=prices[1],
        stock=stock,
        seen_at=at,
        per_customer_limit=limit,
        identifiers=ListingIdentifiers(gtin=ean, brand="Marca", mpn=mpn),
    )


@when(parsers.re(rf"the sources are collected on {AT} and show$"))
def the_sources_show(world: World, at: str, datatable: list[list[str]]) -> None:
    store_products(world)
    shown: dict[str, list[ObservedListing]] = {}
    for row in records_of(datatable):
        shown.setdefault(row["source"], []).append(observed(world, row, instant(at)))
    for source, observations in shown.items():
        world.fakes[source].answer_search(SEARCH, Ok(tuple(observations)))
    world.collect(instant(at), *shown)
    assert [(run.status, run.snapshots, run.closed_listings) for run in world.runs] == [
        ("completed", len(observations), 0) for observations in shown.values()
    ]


@when(parsers.re(rf"no page of (?P<source>\w+) can be read on {AT}"))
def no_page_can_be_read(world: World, source: str, at: str) -> None:
    failure = ConnectorFailure(FailureKind.UNREADABLE, "new layout")
    world.fakes[source].answer_search(SEARCH, Err(failure))
    world.refresh_answers(source, Err(failure))
    world.collect(instant(at), source)
    assert [(run.status, run.health) for run in world.runs] == [("failed", "failing")]


@when(parsers.re(rf"the page of (?P<source>\w+) is gone on {AT}"))
def the_page_is_gone(world: World, source: str, at: str) -> None:
    world.fakes[source].answer_search(SEARCH, Ok(()))
    world.refresh_answers(source, Ok(ListingGone()))
    world.collect(instant(at), source)
    assert [run.closed_listings for run in world.runs] == [1]


@when("the app is closed and opened again")
def the_app_restarts(world: World) -> None:
    world.close()


@when(
    parsers.re(
        r"a plan (?P<stale>that includes stale offers )?(with the deadline (?P<deadline>\S+) )?"
        rf"is (made|asked for) on {AT} for (?P<wanted>.+)"
    )
)
def a_plan_is_made(world: World, stale: str | None, deadline: str | None, at: str, wanted: str) -> None:
    world.clock.set(instant(at))
    lines = tuple(
        ShoppingListLine(name, int(units), (str(world.products[name][0].value),), extra_units_cap=0)
        for units, name in re.findall(r'(\d+) "([^"]+)"', wanted)
    )
    assert lines
    world.result = world.mediator.send(
        CreateBuyPlan(
            "Lista",
            lines,
            include_stale=stale is not None,
            deadline=None if deadline is None else date.fromisoformat(deadline),
        )
    )


@then("the plan buys")
def the_plan_buys(world: World, datatable: list[list[str]]) -> None:
    bought = [
        {
            "order": order.display_name,
            "item": item.line_label,
            "units": str(item.quantity),
            "price": str(item.unit_price.amount),
            "shipping": str(order.shipping.amount),
        }
        for order in world.view().source_orders
        for item in order.items
    ]
    assert bought == records_of(datatable)


@then(parsers.parse('the plan buys nothing and "{label}" is unfulfillable because of "{reason}"'))
def the_plan_buys_nothing(world: World, label: str, reason: str) -> None:
    view = world.view()
    assert (view.source_orders, view.is_complete) == ((), False)
    assert [(line.label, line.reason) for line in view.unfulfillable_lines] == [(label, reason)]


@then(
    parsers.re(rf"the plan (?P<flag>is flagged as using|uses no) stale data, as of {AT}"),
)
def the_age_of_the_data(world: World, flag: str, at: str) -> None:
    view = world.view()
    assert (view.uses_stale_data, view.data_as_of) == (flag == "is flagged as using", instant(at))


@then("the last collection stored 1 suspect snapshot")
def one_suspect_snapshot(world: World) -> None:
    assert [(run.snapshots, run.suspect_snapshots, run.health) for run in world.runs] == [(1, 1, "healthy")]


@then(parsers.re(r'the plan shows (?P<count>\d+) listings? awaiting review, as "(?P<notice>.+)"'))
def the_review_count(world: World, count: str, notice: str) -> None:
    view = world.view()
    assert (view.listings_awaiting_review, view.awaiting_review_notice) == (int(count), notice)


@then("the plan shows no listing awaiting review")
def no_review_count(world: World) -> None:
    view = world.view()
    assert (view.listings_awaiting_review, view.awaiting_review_notice) == (0, None)


@then(parsers.parse("the plan is complete and costs {total}"))
def the_plan_costs(world: World, total: str) -> None:
    view = world.view()
    assert (view.is_complete, view.proven_optimal, view.pay_now) == (True, True, Money.of(total))


@then("every item leads back to its listing")
def every_item_has_its_listing(world: World) -> None:
    listings = SqliteListingRepository(world.engine)
    for order in world.view().source_orders:
        for item in order.items:
            listing = listings.get(ListingId(UUID(item.offer_id)))
            assert listing is not None
            assert listing.title == item.line_label
            source_id = SOURCES[order.source].source_id
            seller = source_id.value if order.seller is None else listing.seller.external_id
            assert listing.key == ListingKey(source_id, seller, listing.external_id)


@then(parsers.re(r'the (?P<order>[\w ]+?) order has shipping (?P<fee>[\d.]+) with basis "(?P<basis>\w+)"$'))
def the_order_shipping_and_basis(world: World, order: str, fee: str, basis: str) -> None:
    [found] = [placed for placed in world.view().source_orders if placed.display_name == order]
    assert (found.shipping, found.shipping_basis) == (Money.of(fee), basis)


@then(parsers.re(r'the expected arrival of "(?P<label>[^"]+)" is (?P<day>\S+), marked as (?P<mark>estimated|quoted)$'))
def the_expected_arrival(world: World, label: str, day: str, mark: str) -> None:
    [item] = [item for order in world.view().source_orders for item in order.items if item.line_label == label]
    assert (item.expected_arrival, item.arrival_is_estimated) == (date.fromisoformat(day), mark == "estimated")


@then("the deadline is met")
def the_deadline_is_met(world: World) -> None:
    view = world.view()
    assert (view.deadline_met, view.late_items) == (True, ())


@then(parsers.parse('the deadline is missed and "{label}" is {days:d} day late, marked as estimated'))
def the_deadline_is_missed(world: World, label: str, days: int) -> None:
    view = world.view()
    assert view.deadline_met is False
    assert [(late.label, late.days_late, late.arrival_is_estimated) for late in view.late_items] == [
        (label, days, True)
    ]


@then(parsers.parse('the plan is refused because "{group}" has no shipping fee, and nothing is saved'))
def the_plan_is_refused(world: World, group: str) -> None:
    assert world.result == Err(MissingShippingFees((group,)))
    assert [world.rows_in(table) for table in ("shopping_lists", "buy_plans")] == [0, 0]


def cep_of(text: str) -> Cep:
    return Cep(text.replace("-", ""))


@given(parsers.parse('the workshop CEP is "{cep}"'))
def the_workshop_cep(world: World, cep: str) -> None:
    world.workshop_cep = cep_of(cep)


@when(parsers.parse('the workshop CEP is changed to "{cep}"'))
def the_workshop_cep_changes(world: World, cep: str) -> None:
    world.close()
    world.workshop_cep = cep_of(cep)


@when(
    parsers.re(
        r"(?P<source>[\w ]+?) quoted (?P<fee>[\d.]+) with (?P<days>\d+) business days "
        rf'for (?P<units>\d+) "(?P<title>[^"]+)" to "(?P<cep>[\d-]+)" on {AT}$'
    )
)
def a_quote_was_stored(
    world: World, source: str, fee: str, days: str, units: str, title: str, cep: str, at: str
) -> None:
    key = BasketKey.of(world.basket_of(source, title, int(units)))
    stored = StoredShippingQuote(SOURCES[source].source_id, cep_of(cep), key, Money.of(fee), int(days), instant(at))
    SqliteShippingQuoteRepository(world.engine).add(stored)


@when(
    parsers.re(
        r"the (?P<source>[\w ]+?) calculator answers (?P<fee>[\d.]+) with (?P<days>\d+) business days "
        r'for (?P<units>\d+) "(?P<title>[^"]+)"$'
    )
)
def the_calculator_answers(world: World, source: str, fee: str, days: str, units: str, title: str) -> None:
    answer = Ok(ShippingQuote(Money.of(fee), int(days)))
    world.fakes[source].answer_shipping_quote(world.basket_of(source, title, int(units)), answer)


@when(parsers.re(r'the (?P<source>[\w ]+?) calculator fails as "(?P<kind>\w+)" for (?P<units>\d+) "(?P<title>[^"]+)"$'))
def the_calculator_fails(world: World, source: str, kind: str, units: str, title: str) -> None:
    failure = ConnectorFailure(FailureKind(kind), "the calculator did not answer")
    world.fakes[source].answer_shipping_quote(world.basket_of(source, title, int(units)), Err(failure))


@then(parsers.re(r"the (?P<source>[\w ]+?) calculator was not asked$"))
def the_calculator_was_not_asked(world: World, source: str) -> None:
    assert world.fakes[source].quote_calls == []


@then(
    parsers.re(r"the (?P<source>[\w ]+?) calculator was asked (?P<times>\d+) times? for the CEP \"(?P<cep>[\d-]+)\"$")
)
def the_calculator_was_asked_for_the_cep(world: World, source: str, times: str, cep: str) -> None:
    assert [asked_cep for _, asked_cep in world.fakes[source].quote_calls] == [cep_of(cep)] * int(times)


@then(parsers.re(r"the (?P<source>[\w ]+?) calculator was asked (?P<times>\d+) times?$"))
def the_calculator_was_asked(world: World, source: str, times: str) -> None:
    assert len(world.fakes[source].quote_calls) == int(times)


@then(parsers.re(r"the plan is complete$"))
def the_plan_is_complete(world: World) -> None:
    assert world.view().is_complete
