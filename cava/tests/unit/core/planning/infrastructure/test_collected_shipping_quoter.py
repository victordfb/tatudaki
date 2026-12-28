import logging
from datetime import datetime, timedelta

import pytest

from cava.core.collection.application.handlers.quote_basket_shipping_handler import QuoteBasketShippingHandler
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.shipping import BasketItem, Cep, ShippingQuote
from cava.core.collection.domain.shipping_quote_validity import BasketKey, StoredShippingQuote
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.in_memory import (
    FakeSourceConnector,
    InMemoryListingRepository,
    InMemoryShippingQuoteRepository,
    InMemorySourceConnectors,
)
from cava.core.planning.application.ports.shipping_quoter import PlannedBasket
from cava.core.planning.domain.offer import OfferId
from cava.core.planning.domain.source_shipping import QuotedShipping
from cava.core.planning.domain.values import OrderGroup
from cava.core.planning.infrastructure.collected_shipping_quoter import CollectedShippingQuoter
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM = Source(SourceId("kabum"), "Kabum")
PICHAU = Source(SourceId("pichau"), "Pichau")
MERCADO_LIVRE = Source(SourceId("mercado-livre"), "Mercado Livre")
WORKSHOP = Cep("70000001")
KABUM_GROUP, PICHAU_GROUP = OrderGroup("Kabum"), OrderGroup("Pichau")


class World:
    def __init__(self, workshop: Cep = WORKSHOP) -> None:
        self.listings = InMemoryListingRepository()
        self.fakes = {source: FakeSourceConnector() for source in (KABUM, PICHAU, MERCADO_LIVRE)}
        self.connectors = InMemorySourceConnectors(self.fakes)
        self.repository = InMemoryShippingQuoteRepository()
        handler = QuoteBasketShippingHandler(self.connectors, self.repository, FakeClock(NOW))
        self.quoter = CollectedShippingQuoter(self.listings, handler, tuple(self.fakes), workshop)

    def listing(self, source: Source, seller: str | None = None, external_id: str | None = None) -> Listing:
        listing_id = ListingId.new()
        listing = Listing(
            listing_id=listing_id,
            source_id=source.source_id,
            external_id=external_id or str(listing_id.value),
            seller=Seller(seller or source.source_id.value, seller or f"{source.name}!"),
            url=f"https://{source.source_id.value}.example/{listing_id.value}",
            title="Part",
            condition=Condition.NEW,
        )
        self.listings.save(listing)
        return listing

    def basket_of(self, *lines: tuple[Listing, int]) -> tuple[BasketItem, ...]:
        return tuple(BasketItem(listing.key, units, listing.url) for listing, units in lines)

    def planned(self, group: OrderGroup, *lines: tuple[Listing, int]) -> PlannedBasket:
        return PlannedBasket(group, tuple((OfferId(str(listing.listing_id.value)), units) for listing, units in lines))


@pytest.fixture
def world() -> World:
    return World()


def test_a_quote_becomes_the_quoted_shipping_of_the_group(world: World) -> None:
    ryzen = world.listing(KABUM)
    world.fakes[KABUM].answer_shipping_quote(world.basket_of((ryzen, 3)), Ok(ShippingQuote(Money.of("39.90"), 4)))

    quoted = world.quoter.quote([world.planned(KABUM_GROUP, (ryzen, 3))])

    assert quoted == {KABUM_GROUP: QuotedShipping(Money.of("39.90"), 4)}


def test_the_only_destination_is_the_workshop_cep() -> None:
    world = World(Cep("70100000"))
    ryzen = world.listing(KABUM)
    world.fakes[KABUM].answer_shipping_quote(world.basket_of((ryzen, 1)), Ok(ShippingQuote(Money.zero(), None)))

    world.quoter.quote([world.planned(KABUM_GROUP, (ryzen, 1))])

    assert [cep for _, cep in world.fakes[KABUM].quote_calls] == [Cep("70100000")]


def test_the_basket_has_the_listing_address_and_the_units_of_the_plan(world: World) -> None:
    ryzen, ssd = world.listing(KABUM), world.listing(KABUM)

    world.quoter.quote([world.planned(KABUM_GROUP, (ryzen, 3), (ssd, 1))])

    [(basket, _)] = world.fakes[KABUM].quote_calls
    assert basket == world.basket_of((ryzen, 3), (ssd, 1))
    assert [item.url for item in basket] == [ryzen.url, ssd.url]


def test_a_source_is_opened_once_for_all_its_groups_and_each_source_has_its_own_connector(world: World) -> None:
    first, second = world.listing(MERCADO_LIVRE, "loja-a"), world.listing(MERCADO_LIVRE, "loja-b")
    kabum = world.listing(KABUM)
    groups = (OrderGroup("Mercado Livre", "Loja A"), OrderGroup("Mercado Livre", "Loja B"))
    for listing in (first, second, kabum):
        world.fakes[MERCADO_LIVRE if listing is not kabum else KABUM].answer_shipping_quote(
            world.basket_of((listing, 1)), Ok(ShippingQuote(Money.of("5.00"), 2))
        )

    quoted = world.quoter.quote(
        [
            world.planned(groups[0], (first, 1)),
            world.planned(KABUM_GROUP, (kabum, 1)),
            world.planned(groups[1], (second, 1)),
        ]
    )

    assert set(quoted) == {*groups, KABUM_GROUP}
    assert world.connectors.opened == [MERCADO_LIVRE.source_id, KABUM.source_id]
    assert [basket[0].listing_key.seller_external_id for basket, _ in world.fakes[MERCADO_LIVRE].quote_calls] == [
        "loja-a",
        "loja-b",
    ]


def test_a_valid_stored_quote_means_the_source_is_not_opened(world: World) -> None:
    ryzen = world.listing(KABUM)
    basket = world.basket_of((ryzen, 3))
    world.repository.add(
        StoredShippingQuote(KABUM.source_id, WORKSHOP, BasketKey.of(basket), Money.zero(), 4, NOW - timedelta(hours=3))
    )

    quoted = world.quoter.quote([world.planned(KABUM_GROUP, (ryzen, 3))])

    assert quoted == {KABUM_GROUP: QuotedShipping(Money.zero(), 4)}
    assert world.connectors.opened == []


@pytest.mark.parametrize("kind", list(FailureKind))
def test_a_failure_leaves_the_group_out_and_is_logged_without_raising(
    world: World, caplog: pytest.LogCaptureFixture, kind: FailureKind
) -> None:
    ryzen = world.listing(KABUM)
    world.fakes[KABUM].answer_shipping_quote(world.basket_of((ryzen, 1)), Err(ConnectorFailure(kind, "why")))

    with caplog.at_level(logging.WARNING):
        quoted = world.quoter.quote([world.planned(KABUM_GROUP, (ryzen, 1))])

    assert quoted == {}
    assert any(kind.value in record.getMessage() for record in caplog.records)


def test_not_delivering_leaves_the_group_out_with_a_warning(world: World, caplog: pytest.LogCaptureFixture) -> None:
    ryzen = world.listing(KABUM)
    world.fakes[KABUM].answer_shipping_quote(world.basket_of((ryzen, 1)), Ok(None))

    with caplog.at_level(logging.WARNING):
        quoted = world.quoter.quote([world.planned(KABUM_GROUP, (ryzen, 1))])

    assert quoted == {}
    assert any("does not deliver" in record.getMessage() for record in caplog.records)


def test_one_failing_source_does_not_hide_the_quote_of_another(world: World) -> None:
    kabum, pichau = world.listing(KABUM), world.listing(PICHAU)
    world.fakes[KABUM].answer_shipping_quote(
        world.basket_of((kabum, 1)), Err(ConnectorFailure(FailureKind.HUMAN_CHECK, "captcha"))
    )
    world.fakes[PICHAU].answer_shipping_quote(world.basket_of((pichau, 1)), Ok(ShippingQuote(Money.of("8.00"), None)))

    quoted = world.quoter.quote([world.planned(KABUM_GROUP, (kabum, 1)), world.planned(PICHAU_GROUP, (pichau, 1))])

    assert quoted == {PICHAU_GROUP: QuotedShipping(Money.of("8.00"), None)}


def test_an_exception_of_a_connector_is_logged_with_its_traceback_and_leaves_the_source_unquoted(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    kabum, pichau = world.listing(KABUM), world.listing(PICHAU)
    world.fakes[KABUM].answer_shipping_quote(world.basket_of((kabum, 1)), RuntimeError("boom"))
    world.fakes[PICHAU].answer_shipping_quote(world.basket_of((pichau, 1)), Ok(ShippingQuote(Money.of("8.00"), 1)))

    with caplog.at_level(logging.ERROR):
        quoted = world.quoter.quote([world.planned(KABUM_GROUP, (kabum, 1)), world.planned(PICHAU_GROUP, (pichau, 1))])

    assert set(quoted) == {PICHAU_GROUP}
    [record] = [record for record in caplog.records if record.exc_info]
    assert isinstance(record.exc_info, tuple)
    assert "boom" in str(record.exc_info[1])
    assert world.connectors.closed[0] == KABUM.source_id


def test_an_offer_whose_id_is_not_a_listing_id_is_left_unquoted(world: World, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        quoted = world.quoter.quote([PlannedBasket(KABUM_GROUP, ((OfferId("kabum-ryzen-5-7600"), 1),))])

    assert quoted == {}
    assert world.connectors.opened == []
    assert any("no listing" in record.getMessage() for record in caplog.records)


def test_an_offer_whose_listing_is_gone_leaves_its_whole_basket_unquoted(world: World) -> None:
    present = world.listing(KABUM)
    gone = OfferId(str(ListingId.new().value))
    planned = PlannedBasket(KABUM_GROUP, ((OfferId(str(present.listing_id.value)), 1), (gone, 1)))

    assert world.quoter.quote([planned]) == {}
    assert world.fakes[KABUM].quote_calls == []


def test_a_group_with_a_source_that_is_not_registered_is_left_unquoted(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    ryzen = world.listing(KABUM)

    with caplog.at_level(logging.WARNING):
        quoted = world.quoter.quote([world.planned(OrderGroup("Elsewhere"), (ryzen, 1))])

    assert quoted == {}
    assert any("not a registered source" in record.getMessage() for record in caplog.records)
    assert world.connectors.opened == []


def test_no_baskets_quote_nothing_and_open_nothing(world: World) -> None:
    assert world.quoter.quote([]) == {}
    assert world.connectors.opened == []


def test_a_seller_group_quotes_only_its_own_items(world: World) -> None:
    mine, theirs = world.listing(MERCADO_LIVRE, "loja-a"), world.listing(MERCADO_LIVRE, "loja-b")
    group = OrderGroup("Mercado Livre", "Loja A")
    world.fakes[MERCADO_LIVRE].answer_shipping_quote(world.basket_of((mine, 2)), Ok(ShippingQuote(Money.of("9.90"), 3)))

    quoted = world.quoter.quote([world.planned(group, (mine, 2))])

    assert quoted == {group: QuotedShipping(Money.of("9.90"), 3)}
    [(basket, _)] = world.fakes[MERCADO_LIVRE].quote_calls
    assert [item.listing_key for item in basket] == [mine.key]
    assert theirs.key not in [item.listing_key for item in basket]
