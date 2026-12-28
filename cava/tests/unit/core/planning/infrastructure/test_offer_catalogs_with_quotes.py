"""A group's real quote in the two offer catalogs (R7, R9): the quote wins, no threshold applies, its days make the
arrival exact, and both catalogs agree."""

from datetime import datetime
from uuid import UUID

import pytest

from cava.core.collection.domain.collection_run import CollectionRunId
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import Condition as ListingCondition
from cava.core.collection.domain.listing_details import Seller
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.in_memory import InMemoryListingRepository, InMemorySourceHealthRepository
from cava.core.identification.infrastructure.in_memory import InMemoryProductRepository, InMemoryReviewItemRepository
from cava.core.planning.domain.offer import FeeCharge, ShippingBasis, ShippingRule
from cava.core.planning.domain.source_shipping import (
    QuotedShipping,
    SourceShippingEstimate,
    SourceShippingRate,
    apply_quotes,
    quote_rule_of,
)
from cava.core.planning.domain.values import OrderGroup, ProductId
from cava.core.planning.infrastructure.collected_offer_catalog import CollectedOfferCatalog
from cava.core.planning.infrastructure.in_memory import InMemoryOfferCatalog
from cava.core.shared_kernel.business_calendar import BusinessCalendar
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money

SEEN = datetime(2026, 12, 21, 9, 0, tzinfo=BUSINESS_TIME_ZONE)  # a Monday
KABUM_SOURCE = Source(SourceId("kabum"), "Kabum")
PICHAU_SOURCE = Source(SourceId("pichau"), "Pichau")
KABUM, PICHAU = OrderGroup("Kabum"), OrderGroup("Pichau")
RYZEN = ProductId(str(UUID(int=7)))
CALENDAR = BusinessCalendar()


def quote(fee: str, days: int | None = None) -> QuotedShipping:
    return QuotedShipping(Money.of(fee), days)


# Domain functions


def test_a_quote_rule_is_a_per_order_fee_with_no_threshold_and_the_quote_basis() -> None:
    assert quote_rule_of(KABUM, quote("0.00", 4)) == ShippingRule(
        KABUM, Money.zero(), None, FeeCharge.PER_ORDER, ShippingBasis.QUOTE
    )


def test_apply_quotes_replaces_the_rule_of_a_quoted_group_even_when_the_fee_is_equal() -> None:
    rules = (ShippingRule(KABUM, Money.of("39.90"), Money.of("300.00")), ShippingRule(PICHAU, Money.of("20.00")))

    applied = apply_quotes(rules, [KABUM, PICHAU], {KABUM: quote("39.90")})

    assert applied == (
        ShippingRule(KABUM, Money.of("39.90"), None, FeeCharge.PER_ORDER, ShippingBasis.QUOTE),
        ShippingRule(PICHAU, Money.of("20.00")),
    )


def test_apply_quotes_leaves_out_a_group_with_neither_quote_nor_rule() -> None:
    assert apply_quotes((ShippingRule(KABUM, Money.zero()),), [KABUM, PICHAU], {}) == (
        ShippingRule(KABUM, Money.zero()),
    )


def test_apply_quotes_gives_a_quoted_group_without_a_rule_a_rule_and_ignores_quotes_of_other_groups() -> None:
    applied = apply_quotes((), [PICHAU], {PICHAU: quote("5.00"), KABUM: quote("9.00")})

    assert applied == (quote_rule_of(PICHAU, quote("5.00")),)


def test_apply_quotes_keeps_the_order_of_the_given_groups() -> None:
    rules = (ShippingRule(KABUM, Money.zero()), ShippingRule(PICHAU, Money.zero()))

    assert [rule.order_group for rule in apply_quotes(rules, [PICHAU, KABUM], {})] == [PICHAU, KABUM]


# In-memory catalog


def test_the_in_memory_catalog_without_quotes_gives_its_own_rules() -> None:
    rules = (ShippingRule(KABUM, Money.of("39.90"), Money.of("300.00")),)
    catalog = InMemoryOfferCatalog((), rules)

    assert catalog.shipping_rules_for(frozenset({KABUM})) == rules
    assert catalog.shipping_rules_for(frozenset({KABUM}), {}) == rules


def test_the_in_memory_catalog_applies_a_quote_over_the_rule() -> None:
    rules = (ShippingRule(KABUM, Money.of("39.90"), Money.of("300.00")), ShippingRule(PICHAU, Money.of("29.90")))
    catalog = InMemoryOfferCatalog((), rules)

    applied = catalog.shipping_rules_for(frozenset({KABUM, PICHAU}), {PICHAU: quote("60.00", 3)})

    assert applied == (
        ShippingRule(KABUM, Money.of("39.90"), Money.of("300.00")),
        ShippingRule(PICHAU, Money.of("60.00"), None, FeeCharge.PER_ORDER, ShippingBasis.QUOTE),
    )


# Collected catalog


class Collected:
    def __init__(self) -> None:
        self.listings = InMemoryListingRepository()

    def add(self, source: Source = KABUM_SOURCE, price: str = "300.00") -> Listing:
        listing_id = ListingId.new()
        listing = Listing(
            listing_id=listing_id,
            source_id=source.source_id,
            external_id=str(listing_id.value),
            seller=Seller(source.source_id.value, f"{source.name}!"),
            url="https://shop.example/1",
            title="Ryzen",
            condition=ListingCondition.NEW,
            per_customer_limit=None,
            product_id=RYZEN.value,
        )
        self.listings.save(listing)
        snapshot = PriceSnapshot(listing_id, CollectionRunId.new(), Money.of(price), None, None, SEEN, False)
        self.listings.record(listing, snapshot)
        return listing

    def catalog(
        self,
        rates: tuple[SourceShippingRate, ...] = (),
        estimates: tuple[SourceShippingEstimate, ...] = (),
    ) -> CollectedOfferCatalog:
        return CollectedOfferCatalog(
            self.listings,
            InMemorySourceHealthRepository(),
            InMemoryReviewItemRepository(InMemoryProductRepository()),
            (KABUM_SOURCE, PICHAU_SOURCE),
            rates,
            estimates,
            CALENDAR,
        )


KABUM_RATE = SourceShippingRate("Kabum", Money.of("39.90"), Money.of("300.00"))
KABUM_ESTIMATE = SourceShippingEstimate("Kabum", Money.of("45.00"), 1, 5)


def test_a_quote_replaces_the_rule_and_its_basis_is_quote() -> None:
    collected = Collected()
    collected.add()

    [rule] = collected.catalog((KABUM_RATE,)).shipping_rules_for(frozenset({KABUM}), {KABUM: quote("0.00", 4)})

    assert rule == ShippingRule(KABUM, Money.zero(), None, FeeCharge.PER_ORDER, ShippingBasis.QUOTE)


def test_without_a_quote_the_rule_stays() -> None:
    [rule] = Collected().catalog((KABUM_RATE,)).shipping_rules_for(frozenset({KABUM}))

    assert rule == ShippingRule(KABUM, Money.of("39.90"), Money.of("300.00"))
    assert rule.basis is ShippingBasis.RULE


def test_a_quote_gives_a_rule_to_a_group_that_had_neither_rate_nor_estimate() -> None:
    [rule] = Collected().catalog().shipping_rules_for(frozenset({KABUM}), {KABUM: quote("12.00")})

    assert rule.basis is ShippingBasis.QUOTE
    assert Collected().catalog().shipping_rules_for(frozenset({KABUM})) == ()


def test_a_quote_of_another_group_changes_nothing() -> None:
    catalog = Collected().catalog((KABUM_RATE,))

    assert catalog.shipping_rules_for(frozenset({KABUM}), {PICHAU: quote("1.00")}) == catalog.shipping_rules_for(
        frozenset({KABUM})
    )


def test_a_quote_with_days_and_an_estimate_row_gives_an_exact_arrival() -> None:
    collected = Collected()
    collected.add()

    [offer] = collected.catalog((KABUM_RATE,), (KABUM_ESTIMATE,)).offers_for(
        frozenset({RYZEN}), {KABUM: quote("0.00", 2)}
    )

    assert offer.expected_arrival == CALENDAR.to_calendar_date(SEEN, 1 + 2)
    assert offer.arrival_is_estimated is False


def test_a_quote_without_days_keeps_the_estimate_days_and_stays_estimated() -> None:
    collected = Collected()
    collected.add()

    [offer] = collected.catalog((KABUM_RATE,), (KABUM_ESTIMATE,)).offers_for(frozenset({RYZEN}), {KABUM: quote("9.00")})

    assert offer.expected_arrival == CALENDAR.to_calendar_date(SEEN, 1 + 5)
    assert offer.arrival_is_estimated is True


def test_without_a_quote_the_arrival_is_the_estimates() -> None:
    collected = Collected()
    collected.add()

    [offer] = collected.catalog((KABUM_RATE,), (KABUM_ESTIMATE,)).offers_for(frozenset({RYZEN}))

    assert offer.expected_arrival == CALENDAR.to_calendar_date(SEEN, 6)
    assert offer.arrival_is_estimated is True


def test_a_quote_with_days_and_no_estimate_row_gives_no_arrival() -> None:
    collected = Collected()
    collected.add()

    [offer] = collected.catalog((KABUM_RATE,)).offers_for(frozenset({RYZEN}), {KABUM: quote("0.00", 2)})

    assert offer.expected_arrival is None


def test_only_the_offers_of_the_quoted_group_get_the_exact_arrival() -> None:
    collected = Collected()
    collected.add(KABUM_SOURCE)
    collected.add(PICHAU_SOURCE)
    catalog = collected.catalog(
        (KABUM_RATE, SourceShippingRate("Pichau", Money.zero())),
        (KABUM_ESTIMATE, SourceShippingEstimate("Pichau", Money.zero(), 1, 5)),
    )

    offers = catalog.offers_for(frozenset({RYZEN}), {KABUM: quote("0.00", 2)})

    assert {offer.order_group: offer.arrival_is_estimated for offer in offers} == {KABUM: False, PICHAU: True}


@pytest.mark.parametrize("quotes", [None, {}])
def test_an_absent_or_empty_quote_mapping_is_the_same(quotes: dict[OrderGroup, QuotedShipping] | None) -> None:
    collected = Collected()
    collected.add()
    catalog = collected.catalog((KABUM_RATE,), (KABUM_ESTIMATE,))

    assert catalog.offers_for(frozenset({RYZEN}), quotes) == catalog.offers_for(frozenset({RYZEN}))
    assert catalog.shipping_rules_for(frozenset({KABUM}), quotes) == catalog.shipping_rules_for(frozenset({KABUM}))


def test_both_catalogs_agree_on_the_rule_of_a_quoted_group() -> None:
    collected = Collected()
    collected.add()
    in_memory = InMemoryOfferCatalog((), (ShippingRule(KABUM, Money.of("39.90"), Money.of("300.00")),))
    quotes = {KABUM: quote("17.50", 3)}

    assert collected.catalog((KABUM_RATE,)).shipping_rules_for(
        frozenset({KABUM}), quotes
    ) == in_memory.shipping_rules_for(frozenset({KABUM}), quotes)


def test_the_catalog_has_no_private_hook_for_quotes_any_more() -> None:
    assert not hasattr(CollectedOfferCatalog, "_quote_for")
