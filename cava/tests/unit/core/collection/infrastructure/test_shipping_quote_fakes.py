from datetime import datetime, timedelta

import pytest

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing_details import ListingKey
from cava.core.collection.domain.shipping import BasketItem, Cep, ShippingQuote
from cava.core.collection.domain.shipping_quote_validity import BasketKey, StoredShippingQuote
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector, InMemoryShippingQuoteRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok

KABUM, PICHAU = SourceId("kabum"), SourceId("pichau")
CEP, OTHER_CEP = Cep("70000001"), Cep("70100000")
NOON = datetime(2026, 12, 20, 12, 0, tzinfo=BUSINESS_TIME_ZONE)
QUOTE = ShippingQuote(Money.of("39.90"), 4)


def item(external_id: str, quantity: int = 1) -> BasketItem:
    return BasketItem(ListingKey(KABUM, "kabum", external_id), quantity, f"https://kabum.example/{external_id}")


def test_a_basket_without_a_script_is_not_delivered_and_the_call_is_recorded() -> None:
    connector = FakeSourceConnector()

    assert connector.shipping_quote((item("a"),), CEP) == Ok(None)
    assert connector.quote_calls == [((item("a"),), CEP)]
    assert connector.calls == []


def test_a_scripted_quote_is_given_whatever_the_order_of_the_items() -> None:
    connector = FakeSourceConnector()
    connector.answer_shipping_quote((item("a"), item("b", 2)), Ok(QUOTE))

    assert connector.shipping_quote((item("b", 2), item("a")), CEP) == Ok(QUOTE)


def test_a_quote_for_another_quantity_is_not_the_scripted_one() -> None:
    connector = FakeSourceConnector(shipping_quotes={BasketKey.of((item("a", 3),)): Ok(QUOTE)})

    assert connector.shipping_quote((item("a", 2),), CEP) == Ok(None)
    assert connector.shipping_quote((item("a", 3),), CEP) == Ok(QUOTE)


def test_a_scripted_failure_is_returned() -> None:
    connector = FakeSourceConnector()
    failure = ConnectorFailure(FailureKind.TIMEOUT, "slow")
    connector.answer_shipping_quote((item("a"),), Err(failure))

    assert connector.shipping_quote((item("a"),), CEP) == Err(failure)


def test_a_scripted_exception_is_raised_and_the_call_is_still_recorded() -> None:
    connector = FakeSourceConnector()
    connector.answer_shipping_quote((item("a"),), RuntimeError("boom"))

    with pytest.raises(RuntimeError, match="boom"):
        connector.shipping_quote((item("a"),), CEP)
    assert len(connector.quote_calls) == 1


def test_an_empty_basket_is_not_delivered_instead_of_a_key_error() -> None:
    assert FakeSourceConnector().shipping_quote((), CEP) == Ok(None)


def stored(
    fee: str, at: datetime, key: BasketKey | None = None, cep: Cep = CEP, source: SourceId = KABUM
) -> StoredShippingQuote:
    return StoredShippingQuote(source, cep, key or BasketKey.of((item("a"),)), Money.of(fee), 3, at)


def test_the_in_memory_store_returns_the_newest_quote_of_exactly_the_key() -> None:
    store = InMemoryShippingQuoteRepository()
    store.add(stored("10.00", NOON))
    store.add(stored("20.00", NOON + timedelta(hours=1)))
    store.add(stored("30.00", NOON + timedelta(hours=2), cep=OTHER_CEP))
    store.add(stored("40.00", NOON + timedelta(hours=3), source=PICHAU))
    store.add(stored("50.00", NOON + timedelta(hours=4), key=BasketKey.of((item("a", 2),))))

    found = store.newest_for(KABUM, CEP, BasketKey.of((item("a"),)))

    assert found is not None
    assert found.fee == Money.of("20.00")


def test_the_in_memory_store_finds_nothing_for_an_unknown_key() -> None:
    store = InMemoryShippingQuoteRepository()
    store.add(stored("10.00", NOON))

    assert store.newest_for(KABUM, OTHER_CEP, BasketKey.of((item("a"),))) is None
    assert store.newest_for(PICHAU, CEP, BasketKey.of((item("a"),))) is None
    assert store.newest_for(KABUM, CEP, BasketKey.of((item("b"),))) is None
