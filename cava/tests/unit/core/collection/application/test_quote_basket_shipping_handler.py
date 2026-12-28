from datetime import datetime, timedelta

import pytest

from cava.core.collection.application.commands.quote_basket_shipping import (
    Failed,
    NotDelivered,
    QuoteBasketShipping,
    Quoted,
    UnknownQuoteSource,
)
from cava.core.collection.application.handlers.quote_basket_shipping_handler import QuoteBasketShippingHandler
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing_details import ListingKey
from cava.core.collection.domain.shipping import BasketItem, Cep, ShippingQuote
from cava.core.collection.domain.shipping_quote_validity import BasketKey, StoredShippingQuote
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.in_memory import (
    FakeSourceConnector,
    InMemoryShippingQuoteRepository,
    InMemorySourceConnectors,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM = Source(SourceId("kabum"), "Kabum")
PICHAU = Source(SourceId("pichau"), "Pichau")
CEP, OTHER_CEP = Cep("70000001"), Cep("70100000")
QUOTE = ShippingQuote(Money.of("39.90"), 4)


def item(external_id: str, quantity: int = 1) -> BasketItem:
    return BasketItem(
        ListingKey(KABUM.source_id, "kabum", external_id), quantity, f"https://kabum.example/{external_id}"
    )


RYZEN_X3 = (item("ryzen", 3),)
RYZEN_X2 = (item("ryzen", 2),)
SSD = (item("ssd"),)


class World:
    def __init__(self) -> None:
        self.kabum = FakeSourceConnector()
        self.pichau = FakeSourceConnector()
        self.connectors = InMemorySourceConnectors({KABUM: self.kabum, PICHAU: self.pichau})
        self.repository = InMemoryShippingQuoteRepository()
        self.clock = FakeClock(NOW)
        self.handler = QuoteBasketShippingHandler(self.connectors, self.repository, self.clock)

    def store(
        self, basket: tuple[BasketItem, ...] = RYZEN_X3, *, age: timedelta = timedelta(hours=1), cep: Cep = CEP
    ) -> None:
        self.repository.add(
            StoredShippingQuote(
                KABUM.source_id, cep, BasketKey.of(basket), QUOTE.fee, QUOTE.delivery_business_days, NOW - age
            )
        )

    def ask(self, basket: tuple[BasketItem, ...] = RYZEN_X3, cep: Cep = CEP) -> object:
        result = self.handler.handle(QuoteBasketShipping(KABUM.source_id, cep, basket))
        assert isinstance(result, Ok), result
        return result.value

    def newest(self, basket: tuple[BasketItem, ...] = RYZEN_X3, cep: Cep = CEP) -> StoredShippingQuote | None:
        return self.repository.newest_for(KABUM.source_id, cep, BasketKey.of(basket))


@pytest.fixture
def world() -> World:
    return World()


# R6: the store


def test_a_valid_stored_quote_is_returned_without_opening_the_connector(world: World) -> None:
    world.store()

    assert world.ask() == Quoted(QUOTE, from_store=True)
    assert world.connectors.opened == []
    assert world.kabum.quote_calls == []


def test_a_quote_exactly_24_hours_old_is_still_taken_from_the_store(world: World) -> None:
    world.store(age=timedelta(hours=24))

    assert world.ask() == Quoted(QUOTE, from_store=True)
    assert world.kabum.quote_calls == []


def test_a_quote_24_hours_and_a_second_old_is_not_used_and_the_source_is_asked(world: World) -> None:
    world.store(age=timedelta(hours=24, seconds=1))
    world.kabum.answer_shipping_quote(RYZEN_X3, Ok(ShippingQuote(Money.of("45.00"), 5)))

    assert world.ask() == Quoted(ShippingQuote(Money.of("45.00"), 5), from_store=False)
    assert len(world.kabum.quote_calls) == 1


def test_a_missing_quote_opens_the_connector_once_and_stores_the_answer_at_the_clock_instant(world: World) -> None:
    world.kabum.answer_shipping_quote(RYZEN_X3, Ok(QUOTE))

    assert world.ask() == Quoted(QUOTE, from_store=False)

    assert world.connectors.opened == [KABUM.source_id]
    assert world.connectors.closed == [KABUM.source_id]
    assert world.kabum.quote_calls == [(RYZEN_X3, CEP)]
    assert world.newest() == StoredShippingQuote(KABUM.source_id, CEP, BasketKey.of(RYZEN_X3), QUOTE.fee, 4, NOW)


def test_the_stored_answer_serves_the_next_request_without_the_connector(world: World) -> None:
    world.kabum.answer_shipping_quote(RYZEN_X3, Ok(QUOTE))

    world.ask()
    second = world.ask()

    assert second == Quoted(QUOTE, from_store=True)
    assert len(world.kabum.quote_calls) == 1


def test_a_quote_without_days_is_stored_without_days(world: World) -> None:
    world.kabum.answer_shipping_quote(RYZEN_X3, Ok(ShippingQuote(Money.zero(), None)))

    world.ask()

    stored = world.newest()
    assert stored is not None
    assert (stored.fee, stored.delivery_business_days) == (Money.zero(), None)


def test_a_quote_dated_after_the_clock_is_still_valid(world: World) -> None:
    world.store(age=timedelta(hours=-2))

    assert world.ask() == Quoted(QUOTE, from_store=True)


def test_a_quote_for_another_cep_is_not_used(world: World) -> None:
    world.store(cep=OTHER_CEP)
    world.kabum.answer_shipping_quote(RYZEN_X3, Ok(ShippingQuote(Money.of("12.00"), 2)))

    assert world.ask(cep=CEP) == Quoted(ShippingQuote(Money.of("12.00"), 2), from_store=False)
    assert world.kabum.quote_calls == [(RYZEN_X3, CEP)]
    stored = world.newest(cep=OTHER_CEP)
    assert stored is not None
    assert stored.fee == QUOTE.fee


def test_a_quote_for_another_basket_is_not_used(world: World) -> None:
    world.store(RYZEN_X3)
    world.kabum.answer_shipping_quote(RYZEN_X2, Ok(ShippingQuote(Money.of("12.00"), 2)))

    assert world.ask(RYZEN_X2) == Quoted(ShippingQuote(Money.of("12.00"), 2), from_store=False)


def test_the_same_items_in_another_order_use_the_stored_quote(world: World) -> None:
    world.store((item("a", 1), item("b", 2)))

    assert world.ask((item("b", 2), item("a", 1))) == Quoted(QUOTE, from_store=True)


def test_the_newest_stored_quote_is_the_one_checked(world: World) -> None:
    world.store(age=timedelta(hours=30))
    world.repository.add(
        StoredShippingQuote(KABUM.source_id, CEP, BasketKey.of(RYZEN_X3), Money.of("1.00"), 1, NOW - timedelta(hours=2))
    )

    assert world.ask() == Quoted(ShippingQuote(Money.of("1.00"), 1), from_store=True)


# R6: failures and refusals are not stored


@pytest.mark.parametrize("kind", list(FailureKind))
def test_a_failure_is_returned_and_nothing_is_stored(world: World, kind: FailureKind) -> None:
    failure = ConnectorFailure(kind, "why")
    world.kabum.answer_shipping_quote(RYZEN_X3, Err(failure))

    assert world.ask() == Failed(failure)
    assert world.newest() is None


def test_not_delivering_is_returned_and_nothing_is_stored(world: World) -> None:
    world.kabum.answer_shipping_quote(RYZEN_X3, Ok(None))

    assert world.ask() == NotDelivered()
    assert world.newest() is None


def test_a_failure_leaves_an_expired_quote_unused_and_untouched(world: World) -> None:
    world.store(age=timedelta(hours=25))
    world.kabum.answer_shipping_quote(RYZEN_X3, Err(ConnectorFailure(FailureKind.TIMEOUT, "slow")))

    assert isinstance(world.ask(), Failed)
    stored = world.newest()
    assert stored is not None
    assert stored.quoted_at == NOW - timedelta(hours=25)


def test_an_exception_of_the_connector_propagates_and_the_connector_is_closed(world: World) -> None:
    world.kabum.answer_shipping_quote(RYZEN_X3, RuntimeError("boom"))

    with pytest.raises(RuntimeError, match="boom"):
        world.handler.handle(QuoteBasketShipping(KABUM.source_id, CEP, RYZEN_X3))

    assert world.connectors.closed == [KABUM.source_id]
    assert world.newest() is None


def test_an_unregistered_source_is_an_error_and_nothing_is_opened(world: World) -> None:
    result = world.handler.handle(QuoteBasketShipping(SourceId("elsewhere"), CEP, RYZEN_X3))

    assert result == Err(UnknownQuoteSource(SourceId("elsewhere")))
    assert world.connectors.opened == []
    assert "elsewhere" in UnknownQuoteSource(SourceId("elsewhere")).message


# quote_baskets: one connector for many baskets


def test_many_baskets_open_the_source_once_and_only_for_the_missing_quotes(world: World) -> None:
    world.store(RYZEN_X3)
    world.kabum.answer_shipping_quote(RYZEN_X2, Ok(ShippingQuote(Money.of("12.00"), 2)))
    world.kabum.answer_shipping_quote(SSD, Ok(None))

    outcomes = world.handler.quote_baskets(KABUM.source_id, CEP, [RYZEN_X3, RYZEN_X2, SSD])

    assert outcomes == (
        Quoted(QUOTE, from_store=True),
        Quoted(ShippingQuote(Money.of("12.00"), 2), from_store=False),
        NotDelivered(),
    )
    assert world.connectors.opened == [KABUM.source_id]
    assert [basket for basket, _ in world.kabum.quote_calls] == [RYZEN_X2, SSD]


def test_all_baskets_stored_open_nothing(world: World) -> None:
    world.store(RYZEN_X3)
    world.store(SSD)

    outcomes = world.handler.quote_baskets(KABUM.source_id, CEP, [RYZEN_X3, SSD])

    assert all(isinstance(outcome, Quoted) and outcome.from_store for outcome in outcomes)
    assert world.connectors.opened == []


def test_after_the_first_failure_the_source_is_not_asked_again(world: World) -> None:
    failure = ConnectorFailure(FailureKind.HUMAN_CHECK, "captcha")
    world.kabum.answer_shipping_quote(RYZEN_X3, Err(failure))
    world.kabum.answer_shipping_quote(RYZEN_X2, Ok(QUOTE))

    outcomes = world.handler.quote_baskets(KABUM.source_id, CEP, [RYZEN_X3, RYZEN_X2, SSD])

    assert outcomes == (Failed(failure), Failed(failure), Failed(failure))
    assert len(world.kabum.quote_calls) == 1
    assert world.newest(RYZEN_X2) is None


def test_a_stored_basket_after_a_failure_still_gets_its_stored_quote(world: World) -> None:
    failure = ConnectorFailure(FailureKind.TIMEOUT, "slow")
    world.store(SSD)
    world.kabum.answer_shipping_quote(RYZEN_X3, Err(failure))

    outcomes = world.handler.quote_baskets(KABUM.source_id, CEP, [RYZEN_X3, SSD])

    assert outcomes == (Failed(failure), Quoted(QUOTE, from_store=True))


def test_not_delivering_does_not_stop_the_other_baskets(world: World) -> None:
    world.kabum.answer_shipping_quote(RYZEN_X3, Ok(None))
    world.kabum.answer_shipping_quote(SSD, Ok(QUOTE))

    outcomes = world.handler.quote_baskets(KABUM.source_id, CEP, [RYZEN_X3, SSD])

    assert outcomes == (NotDelivered(), Quoted(QUOTE, from_store=False))
    assert len(world.kabum.quote_calls) == 2


def test_an_empty_basket_fails_without_asking_the_source(world: World) -> None:
    outcomes = world.handler.quote_baskets(KABUM.source_id, CEP, [()])

    [outcome] = outcomes
    assert isinstance(outcome, Failed)
    assert outcome.failure.kind is FailureKind.UNEXPECTED
    assert world.connectors.opened == []


def test_no_baskets_give_no_outcomes_and_open_nothing(world: World) -> None:
    assert world.handler.quote_baskets(KABUM.source_id, CEP, []) == ()
    assert world.connectors.opened == []


def test_the_quotes_of_one_source_never_serve_another(world: World) -> None:
    world.store()
    pichau_item = BasketItem(ListingKey(PICHAU.source_id, "kabum", "ryzen"), 3, "https://pichau.example/ryzen")
    world.pichau.answer_shipping_quote((pichau_item,), Ok(ShippingQuote(Money.of("7.00"), 1)))

    result = world.handler.handle(QuoteBasketShipping(PICHAU.source_id, CEP, (pichau_item,)))

    assert result == Ok(Quoted(ShippingQuote(Money.of("7.00"), 1), from_store=False))
    assert world.connectors.opened == [PICHAU.source_id]
