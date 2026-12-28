"""The issue's four criteria and the rest of R7 to R10, through the real mediator, SQLite and the real solver, with
in-memory connectors that answer the calculator."""

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from cava.app.composition_root import build_collected_offer_catalog, build_mediator, build_shipping_quoter
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.application.commands.quote_basket_shipping import (
    Failed,
    NotDelivered,
    QuoteBasketShipping,
    Quoted,
    UnknownQuoteSource,
)
from cava.core.collection.domain.collection_run import CollectionRun
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.shipping import BasketItem, Cep, ShippingQuote
from cava.core.collection.domain.shipping_quote_validity import BasketKey, StoredShippingQuote
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector, InMemorySourceConnectors
from cava.core.collection.infrastructure.persistence.sqlite_collection_run_repository import (
    SqliteCollectionRunRepository,
)
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.collection.infrastructure.persistence.sqlite_shipping_quote_repository import (
    SqliteShippingQuoteRepository,
)
from cava.core.planning.application.commands.create_buy_plan import CreateBuyPlan, ShoppingListLine
from cava.core.planning.application.queries.get_plan import BuyPlanView, GetPlan
from cava.core.planning.domain.source_shipping import SourceShippingEstimate, SourceShippingRate
from cava.core.planning.infrastructure.in_memory import InMemoryCashbackCatalog, InMemoryCouponCatalog
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok

NOW = datetime(2026, 12, 21, 10, 0, tzinfo=BUSINESS_TIME_ZONE)  # a Monday
SEEN = NOW - timedelta(hours=1)
KABUM, PICHAU = Source(SourceId("kabum"), "Kabum"), Source(SourceId("pichau"), "Pichau")
WORKSHOP = Cep("70000001")
PRODUCT = "01a2b9f8-ad20-7417-b734-e983affe9b82"
CARD = ShoppingListLine("Ryzen 5 7600", 3, (PRODUCT,), extra_units_cap=0)


@dataclass
class World:
    engine: Engine
    workshop: Cep = WORKSHOP
    rates: tuple[SourceShippingRate, ...] = ()
    estimates: tuple[SourceShippingEstimate, ...] = ()
    clock: FakeClock = field(default_factory=lambda: FakeClock(NOW))
    fakes: dict[Source, FakeSourceConnector] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.fakes = {KABUM: FakeSourceConnector(), PICHAU: FakeSourceConnector()}
        self.connectors = InMemorySourceConnectors(self.fakes)

    def listing(self, source: Source, price: str, units_in_stock: int | None = None) -> Listing:
        listing_id = ListingId.new()
        listing = Listing(
            listing_id=listing_id,
            source_id=source.source_id,
            external_id=str(listing_id.value),
            seller=Seller(source.source_id.value, f"{source.name}!"),
            url=f"https://{source.source_id.value}.example/{listing_id.value}",
            title="Ryzen 5 7600",
            condition=Condition.NEW,
            product_id=PRODUCT,
        )
        repository = SqliteListingRepository(self.engine)
        repository.save(listing)
        run = CollectionRun.start(source.source_id, SEEN).read_succeeded().finish(SEEN)
        SqliteCollectionRunRepository(self.engine).add(run)
        snapshot = PriceSnapshot(listing_id, run.run_id, Money.of(price), None, units_in_stock, SEEN, False)
        repository.record(listing, snapshot)
        return listing

    def basket(self, listing: Listing, units: int = 3) -> tuple[BasketItem, ...]:
        return (BasketItem(listing.key, units, listing.url),)

    def store_quote(
        self, listing: Listing, fee: str, days: int | None, age: timedelta, cep: Cep = WORKSHOP, units: int = 3
    ) -> None:
        key = BasketKey.of(self.basket(listing, units))
        SqliteShippingQuoteRepository(self.engine).add(
            StoredShippingQuote(listing.source_id, cep, key, Money.of(fee), days, NOW - age)
        )

    def plan(self, quoted: bool = True, line: ShoppingListLine = CARD) -> BuyPlanView:
        catalog = build_collected_offer_catalog(self.engine, (KABUM, PICHAU), self.rates, self.estimates)
        mediator = build_mediator(
            engine=self.engine,
            clock=self.clock,
            offer_catalog=catalog,
            coupon_catalog=InMemoryCouponCatalog(),
            cashback_catalog=InMemoryCashbackCatalog(),
            source_connectors=self.connectors,
            shipping_quoter=build_shipping_quoter(self.engine, self.connectors, self.workshop, self.clock)
            if quoted
            else None,
        )
        created = mediator.send(CreateBuyPlan("Lista", (line,)))
        assert isinstance(created, Ok), created
        viewed = mediator.send(GetPlan(created.value.buy_plan_id))
        assert isinstance(viewed, Ok)
        return viewed.value

    def stored_quotes(self) -> int:
        with self.engine.connect() as connection:
            return int(connection.execute(text("SELECT count(*) FROM shipping_quotes")).scalar_one())


@pytest.fixture
def world(tmp_path: Path) -> World:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return World(engine)


def order_of(view: BuyPlanView, name: str) -> tuple[Money, str | None]:
    [order] = [order for order in view.source_orders if order.display_name == name]
    return order.shipping, order.shipping_basis


KABUM_RULE = SourceShippingRate("Kabum", Money.of("39.90"), Money.of("300.00"))
PICHAU_RULE = SourceShippingRate("Pichau", Money.of("29.90"))


# Criterion 1


def test_a_stored_real_quote_is_preferred_over_the_rule(world: World) -> None:
    world.rates = (KABUM_RULE,)
    ryzen = world.listing(KABUM, "90.00")  # 3 units cost 270.00, so the rule would charge 39.90
    world.store_quote(ryzen, "0.00", 4, age=timedelta(hours=2))

    view = world.plan()

    assert order_of(view, "Kabum") == (Money.zero(), "quote")
    assert world.fakes[KABUM].quote_calls == []
    assert world.connectors.opened == []


def test_the_same_plan_without_the_quote_pays_the_rule(world: World) -> None:
    world.rates = (KABUM_RULE,)
    world.listing(KABUM, "90.00")

    view = world.plan()

    assert order_of(view, "Kabum") == (Money.of("39.90"), "rule")


def test_a_plan_made_without_a_quoter_pays_the_rule_even_with_a_stored_quote(world: World) -> None:
    world.rates = (KABUM_RULE,)
    ryzen = world.listing(KABUM, "90.00")
    world.store_quote(ryzen, "0.00", 4, age=timedelta(hours=2))

    assert order_of(world.plan(quoted=False), "Kabum") == (Money.of("39.90"), "rule")


# Criterion 2


def test_a_quote_25_hours_old_is_not_used_and_the_rule_stays_when_the_source_has_no_answer(world: World) -> None:
    world.rates = (KABUM_RULE,)
    ryzen = world.listing(KABUM, "90.00")
    world.store_quote(ryzen, "0.00", 4, age=timedelta(hours=25))

    view = world.plan()

    assert order_of(view, "Kabum") == (Money.of("39.90"), "rule")
    assert len(world.fakes[KABUM].quote_calls) == 1


def test_a_quote_25_hours_old_and_a_failing_source_keep_the_rule_and_the_plan(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    world.rates = (KABUM_RULE,)
    ryzen = world.listing(KABUM, "90.00")
    world.store_quote(ryzen, "0.00", 4, age=timedelta(hours=25))
    world.fakes[KABUM].answer_shipping_quote(
        world.basket(ryzen), Err(ConnectorFailure(FailureKind.TIMEOUT, "slow calculator"))
    )

    with caplog.at_level(logging.WARNING):
        view = world.plan()

    assert order_of(view, "Kabum") == (Money.of("39.90"), "rule")
    assert any("timeout" in record.getMessage() for record in caplog.records)


def test_a_quote_exactly_24_hours_old_is_still_used(world: World) -> None:
    world.rates = (KABUM_RULE,)
    ryzen = world.listing(KABUM, "90.00")
    world.store_quote(ryzen, "0.00", 4, age=timedelta(hours=24))

    assert order_of(world.plan(), "Kabum") == (Money.zero(), "quote")


# Criterion 3


def test_a_quote_for_another_cep_is_not_used_and_the_connector_is_asked_with_the_workshop_cep(world: World) -> None:
    world.rates = (KABUM_RULE,)
    ryzen = world.listing(KABUM, "90.00")
    world.store_quote(ryzen, "0.00", 4, age=timedelta(hours=1), cep=WORKSHOP)
    world.workshop = Cep("70100000")

    view = world.plan()

    assert order_of(view, "Kabum") == (Money.of("39.90"), "rule")
    assert [cep for _, cep in world.fakes[KABUM].quote_calls] == [Cep("70100000")]


def test_a_quote_for_another_cep_is_replaced_by_the_answer_of_the_connector(world: World) -> None:
    world.rates = (KABUM_RULE,)
    ryzen = world.listing(KABUM, "90.00")
    world.store_quote(ryzen, "0.00", 4, age=timedelta(hours=1))
    world.workshop = Cep("70100000")
    world.fakes[KABUM].answer_shipping_quote(world.basket(ryzen), Ok(ShippingQuote(Money.of("12.00"), 2)))

    view = world.plan()

    assert order_of(view, "Kabum") == (Money.of("12.00"), "quote")
    assert world.stored_quotes() == 2


def test_every_quote_is_asked_for_the_workshop_cep_and_for_no_other(world: World) -> None:
    world.rates = (KABUM_RULE, PICHAU_RULE)
    world.listing(KABUM, "90.00")
    world.listing(PICHAU, "95.00")

    world.plan()

    ceps = {cep for fake in world.fakes.values() for _, cep in fake.quote_calls}
    assert ceps <= {WORKSHOP}


# Criterion 4


def test_a_dearer_quote_solves_again_and_the_plan_keeps_the_source_when_it_is_still_the_cheapest(
    world: World,
) -> None:
    world.rates = (PICHAU_RULE,)
    pichau = world.listing(PICHAU, "1000.00")
    world.fakes[PICHAU].answer_shipping_quote(world.basket(pichau, 3), Ok(ShippingQuote(Money.of("60.00"), 3)))

    view = world.plan()

    assert order_of(view, "Pichau") == (Money.of("60.00"), "quote")
    assert len(world.fakes[PICHAU].quote_calls) == 1  # the second round is served by the store
    assert world.stored_quotes() == 1


def test_a_dearer_quote_moves_the_plan_to_a_source_that_is_cheaper_with_the_quoted_fee(world: World) -> None:
    world.rates = (PICHAU_RULE, SourceShippingRate("Kabum", Money.zero()))
    pichau = world.listing(PICHAU, "1000.00")
    world.listing(KABUM, "1010.00")
    world.fakes[PICHAU].answer_shipping_quote(world.basket(pichau, 3), Ok(ShippingQuote(Money.of("60.00"), 3)))

    view = world.plan()

    assert [order.display_name for order in view.source_orders] == ["Kabum"]
    assert order_of(view, "Kabum") == (Money.zero(), "rule")


def test_a_source_that_fails_is_not_asked_twice_in_one_plan(world: World) -> None:
    world.rates = (PICHAU_RULE,)
    pichau = world.listing(PICHAU, "1000.00")
    world.fakes[PICHAU].answer_shipping_quote(
        world.basket(pichau, 3), Err(ConnectorFailure(FailureKind.HUMAN_CHECK, "captcha"))
    )

    view = world.plan()

    assert order_of(view, "Pichau") == (Money.of("29.90"), "rule")
    assert len(world.fakes[PICHAU].quote_calls) == 1


# R9


def test_only_the_quoted_order_shows_the_quote_basis(world: World) -> None:
    world.rates = (KABUM_RULE, PICHAU_RULE)
    kabum = world.listing(KABUM, "50.00", units_in_stock=2)
    world.listing(PICHAU, "95.00")
    world.store_quote(kabum, "5.00", 2, age=timedelta(hours=1), units=2)

    view = world.plan()

    assert [(order.display_name, order.shipping_basis) for order in view.source_orders] == [
        ("Kabum", "quote"),
        ("Pichau", "rule"),
    ]
    assert order_of(view, "Kabum")[0] == Money.of("5.00")


def test_an_order_with_a_free_quote_has_the_quote_basis(world: World) -> None:
    world.rates = (SourceShippingRate("Kabum", Money.of("39.90")),)
    ryzen = world.listing(KABUM, "1000.00")  # the rule would charge 39.90 and the threshold is never reached
    world.store_quote(ryzen, "0.00", 2, age=timedelta(hours=1))

    assert order_of(world.plan(), "Kabum") == (Money.zero(), "quote")


def only_item_of(view: BuyPlanView) -> tuple[bool, date | None]:
    [item] = [item for order in view.source_orders for item in order.items]
    return item.arrival_is_estimated, item.expected_arrival


def test_a_quote_with_days_and_an_estimate_row_gives_an_exact_arrival(world: World) -> None:
    world.rates = (KABUM_RULE,)
    world.estimates = (SourceShippingEstimate("Kabum", Money.of("40.00"), 1, 5),)
    ryzen = world.listing(KABUM, "90.00")
    world.store_quote(ryzen, "10.00", 3, age=timedelta(hours=1))

    estimated, arrival = only_item_of(world.plan())

    assert estimated is False
    # Seen on Monday the 21st: 1 handling and 3 quoted business days, with the 25th a holiday.
    assert arrival == date(2026, 12, 28)


def test_a_quote_without_days_keeps_the_estimated_arrival(world: World) -> None:
    world.rates = (KABUM_RULE,)
    world.estimates = (SourceShippingEstimate("Kabum", Money.of("40.00"), 1, 5),)
    ryzen = world.listing(KABUM, "90.00")
    world.store_quote(ryzen, "10.00", None, age=timedelta(hours=1))

    estimated, arrival = only_item_of(world.plan())

    assert estimated is True
    assert arrival is not None


# R6, R10: the mediator command


def test_the_quote_command_is_registered_in_the_mediator_and_uses_the_store(world: World) -> None:
    ryzen = world.listing(KABUM, "90.00")
    world.fakes[KABUM].answer_shipping_quote(world.basket(ryzen), Ok(ShippingQuote(Money.of("22.00"), 2)))
    mediator = build_mediator(
        engine=world.engine,
        clock=world.clock,
        offer_catalog=build_collected_offer_catalog(world.engine, (KABUM,), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=world.connectors,
    )
    command = QuoteBasketShipping(KABUM.source_id, WORKSHOP, world.basket(ryzen))

    first = mediator.send(command)
    second = mediator.send(command)

    assert first == Ok(Quoted(ShippingQuote(Money.of("22.00"), 2), from_store=False))
    assert second == Ok(Quoted(ShippingQuote(Money.of("22.00"), 2), from_store=True))
    assert len(world.fakes[KABUM].quote_calls) == 1
    assert mediator.send(QuoteBasketShipping(SourceId("elsewhere"), WORKSHOP, world.basket(ryzen))) == Err(
        UnknownQuoteSource(SourceId("elsewhere"))
    )


def test_the_command_reports_not_delivered_and_failure_and_stores_neither(world: World) -> None:
    ryzen = world.listing(KABUM, "90.00")
    pichau = world.listing(PICHAU, "90.00")
    world.fakes[PICHAU].answer_shipping_quote(
        world.basket(pichau), Err(ConnectorFailure(FailureKind.UNREADABLE, "new layout"))
    )
    mediator = build_mediator(
        engine=world.engine,
        clock=world.clock,
        offer_catalog=build_collected_offer_catalog(world.engine, (KABUM, PICHAU), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=world.connectors,
    )

    undelivered = mediator.send(QuoteBasketShipping(KABUM.source_id, WORKSHOP, world.basket(ryzen)))
    failed = mediator.send(QuoteBasketShipping(PICHAU.source_id, WORKSHOP, world.basket(pichau)))

    assert undelivered == Ok(NotDelivered())
    assert failed == Ok(Failed(ConnectorFailure(FailureKind.UNREADABLE, "new layout")))
    assert world.stored_quotes() == 0


def test_a_database_error_while_storing_propagates(world: World) -> None:
    ryzen = world.listing(KABUM, "90.00")
    world.fakes[KABUM].answer_shipping_quote(world.basket(ryzen), Ok(ShippingQuote(Money.of("22.00"), 2)))
    with world.engine.begin() as connection:
        connection.execute(text("DROP TABLE shipping_quotes"))
    mediator = build_mediator(
        engine=world.engine,
        clock=world.clock,
        offer_catalog=build_collected_offer_catalog(world.engine, (KABUM,), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=world.connectors,
    )

    with pytest.raises(Exception, match="shipping_quotes"):
        mediator.send(QuoteBasketShipping(KABUM.source_id, WORKSHOP, world.basket(ryzen)))
