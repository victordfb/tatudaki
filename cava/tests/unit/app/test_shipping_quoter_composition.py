from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine

from cava.app.composition_root import build_mediator, build_shipping_quoter
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.application.commands.quote_basket_shipping import QuoteBasketShipping, Quoted
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.shipping import BasketItem, Cep, ShippingQuote
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector, InMemorySourceConnectors
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.planning.application.commands.create_buy_plan import CreateBuyPlan, ShoppingListLine
from cava.core.planning.application.ports.shipping_quoter import PlannedBasket
from cava.core.planning.domain.offer import Offer, OfferId, ShippingRule
from cava.core.planning.domain.source_shipping import QuotedShipping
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

NOW = datetime(2026, 12, 21, 10, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM = Source(SourceId("kabum"), "Kabum")
WORKSHOP = Cep("70000001")


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return engine


class RecordingQuoter:
    def __init__(self) -> None:
        self.calls: list[list[PlannedBasket]] = []

    def quote(self, baskets: Sequence[PlannedBasket]) -> Mapping[OrderGroup, QuotedShipping]:
        self.calls.append(list(baskets))
        return {}


def mediator_with(engine: Engine, quoter: RecordingQuoter | None, fake: FakeSourceConnector | None = None) -> Mediator:
    group = OrderGroup("Kabum")
    offer = Offer(
        offer_id=OfferId("kabum-fan"),
        product_id=ProductId("fan"),
        order_group=group,
        condition=PlanningCondition.NEW,
        unit_prices=frozendict({PaymentMethod.CARD: Money.of("50.00")}),
        stock=None,
        per_customer_limit=None,
        seen_at=NOW,
        expected_arrival=None,
    )
    return build_mediator(
        engine=engine,
        clock=FakeClock(NOW),
        offer_catalog=InMemoryOfferCatalog((offer,), (ShippingRule(group, Money.zero()),)),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=InMemorySourceConnectors({KABUM: fake or FakeSourceConnector()}),
        shipping_quoter=quoter,
    )


def test_a_quoter_given_to_the_mediator_is_asked_for_the_baskets_of_a_plan(engine: Engine) -> None:
    quoter = RecordingQuoter()
    mediator = mediator_with(engine, quoter)

    result = mediator.send(CreateBuyPlan("Lista", (ShoppingListLine("Fan", 2, ("fan",), extra_units_cap=0),)))

    assert isinstance(result, Ok)
    assert quoter.calls == [[PlannedBasket(OrderGroup("Kabum"), ((OfferId("kabum-fan"), 2),))]]


def test_without_a_quoter_nothing_is_quoted_and_the_plan_is_made(engine: Engine) -> None:
    fake = FakeSourceConnector()
    mediator = mediator_with(engine, None, fake)

    result = mediator.send(CreateBuyPlan("Lista", (ShoppingListLine("Fan", 2, ("fan",), extra_units_cap=0),)))

    assert isinstance(result, Ok)
    assert fake.quote_calls == []


def test_the_quote_command_is_registered_even_without_a_quoter(engine: Engine) -> None:
    fake = FakeSourceConnector()
    item = BasketItem(
        Listing(
            ListingId.new(),
            KABUM.source_id,
            "fan",
            Seller("kabum", "Kabum!"),
            "https://kabum.example/fan",
            "Fan",
            Condition.NEW,
        ).key,
        2,
        "https://kabum.example/fan",
    )
    fake.answer_shipping_quote((item,), Ok(ShippingQuote(Money.of("9.90"), 2)))
    mediator = mediator_with(engine, None, fake)

    result = mediator.send(QuoteBasketShipping(KABUM.source_id, WORKSHOP, (item,)))

    assert result == Ok(Quoted(ShippingQuote(Money.of("9.90"), 2), from_store=False))


def test_build_shipping_quoter_asks_the_sources_for_the_workshop_cep_only(engine: Engine) -> None:
    fake = FakeSourceConnector()
    listing = Listing(
        ListingId.new(),
        KABUM.source_id,
        "fan",
        Seller("kabum", "Kabum!"),
        "https://kabum.example/fan",
        "Fan",
        Condition.NEW,
    )
    SqliteListingRepository(engine).save(listing)
    fake.answer_shipping_quote((BasketItem(listing.key, 2, listing.url),), Ok(ShippingQuote(Money.of("9.90"), 2)))
    quoter = build_shipping_quoter(engine, InMemorySourceConnectors({KABUM: fake}), WORKSHOP, FakeClock(NOW))

    quoted = quoter.quote([PlannedBasket(OrderGroup("Kabum"), ((OfferId(str(listing.listing_id.value)), 2),))])

    assert quoted == {OrderGroup("Kabum"): QuotedShipping(Money.of("9.90"), 2)}
    assert [cep for _, cep in fake.quote_calls] == [WORKSHOP]


def test_the_quoter_stores_what_it_reads_for_the_next_plan(engine: Engine) -> None:
    fake = FakeSourceConnector()
    listing = Listing(
        ListingId.new(),
        KABUM.source_id,
        "fan",
        Seller("kabum", "Kabum!"),
        "https://kabum.example/fan",
        "Fan",
        Condition.NEW,
    )
    SqliteListingRepository(engine).save(listing)
    fake.answer_shipping_quote((BasketItem(listing.key, 2, listing.url),), Ok(ShippingQuote(Money.of("9.90"), 2)))
    quoter = build_shipping_quoter(engine, InMemorySourceConnectors({KABUM: fake}), WORKSHOP, FakeClock(NOW))
    basket = PlannedBasket(OrderGroup("Kabum"), ((OfferId(str(listing.listing_id.value)), 2),))

    quoter.quote([basket])
    quoter.quote([basket])

    assert len(fake.quote_calls) == 1
