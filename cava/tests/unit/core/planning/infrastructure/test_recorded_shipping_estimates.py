from collections.abc import Mapping
from datetime import date, datetime

from cava.core.collection.domain.collection_run import CollectionRunId
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import Condition as ListingCondition
from cava.core.collection.domain.listing_details import Seller
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.in_memory import InMemoryListingRepository, InMemorySourceHealthRepository
from cava.core.identification.infrastructure.in_memory import InMemoryProductRepository, InMemoryReviewItemRepository
from cava.core.planning.domain.offer import ShippingBasis
from cava.core.planning.domain.source_shipping import SourceShippingEstimate
from cava.core.planning.domain.values import OrderGroup, ProductId
from cava.core.planning.infrastructure.collected_offer_catalog import CollectedOfferCatalog
from cava.core.planning.infrastructure.recorded_shipping_estimates import RecordedShippingEstimates
from cava.core.purchasing.application.ports.shipping_actuals import RecordedShipping
from cava.core.shared_kernel.business_calendar import BusinessCalendar
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money

SEEN = datetime(2026, 12, 18, 10, 0, tzinfo=BUSINESS_TIME_ZONE)  # a Friday
KABUM = Source(SourceId("kabum"), "Kabum")
PICHAU = Source(SourceId("pichau"), "Pichau")
SSD = ProductId("ssd")
ESTIMATE = SourceShippingEstimate("Kabum", Money.of("45.00"), 2, 5)


class FakeActuals:
    def __init__(self, by_source: Mapping[str, list[RecordedShipping]]) -> None:
        self._by_source = by_source
        self.asked: list[tuple[str, int]] = []

    def recent(self, source: str, limit: int) -> tuple[RecordedShipping, ...]:
        self.asked.append((source, limit))
        return tuple(self._by_source.get(source, [])[:limit])


def paid(*amounts: str) -> list[RecordedShipping]:
    return [RecordedShipping(Money.of(amount), None) for amount in amounts]


def test_the_adapter_reads_the_newest_five_of_each_source_and_adjusts_each_estimate() -> None:
    actuals = FakeActuals({"Kabum": paid("20.00", "30.00", "40.00")})
    pichau = SourceShippingEstimate("Pichau", Money.of("15.00"), 1, 2)

    adjusted = RecordedShippingEstimates(actuals).adjusted({"Kabum": ESTIMATE, "Pichau": pichau})

    assert adjusted == {"Kabum": SourceShippingEstimate("Kabum", Money.of("30.00"), 2, 5), "Pichau": pichau}
    assert sorted(actuals.asked) == [("Kabum", 5), ("Pichau", 5)]


def test_a_source_without_an_estimate_stays_without_one() -> None:
    actuals = FakeActuals({"Pichau": paid("1.00", "1.00", "1.00")})

    assert RecordedShippingEstimates(actuals).adjusted({"Kabum": ESTIMATE}) == {"Kabum": ESTIMATE}
    assert RecordedShippingEstimates(actuals).adjusted({}) == {}
    assert actuals.asked == [("Kabum", 5)]


def test_the_arrival_days_of_the_actuals_correct_the_shipping_days() -> None:
    actuals = FakeActuals({"Kabum": [RecordedShipping(None, 4), RecordedShipping(None, 6), RecordedShipping(None, 8)]})

    adjusted = RecordedShippingEstimates(actuals).adjusted({"Kabum": ESTIMATE})

    assert adjusted["Kabum"].shipping_business_days == 4  # median 6 - handling 2


def catalog_with(
    adjuster: RecordedShippingEstimates | None, estimate: SourceShippingEstimate = ESTIMATE
) -> CollectedOfferCatalog:
    listings = InMemoryListingRepository()
    listing_id = ListingId.new()
    listing = Listing(
        listing_id=listing_id,
        source_id=KABUM.source_id,
        external_id=str(listing_id.value),
        seller=Seller("kabum", "Kabum!"),
        url="https://shop.example/1",
        title="SSD",
        condition=ListingCondition.NEW,
        per_customer_limit=None,
        product_id=SSD.value,
    )
    listings.save(listing)
    listings.record(
        listing,
        PriceSnapshot(listing.listing_id, CollectionRunId.new(), Money.of("300.00"), None, None, SEEN, False),
    )
    return CollectedOfferCatalog(
        listings,
        InMemorySourceHealthRepository(),
        InMemoryReviewItemRepository(InMemoryProductRepository()),
        (KABUM, PICHAU),
        (),
        (estimate,),
        BusinessCalendar(),
        adjuster,
    )


def test_the_catalog_without_an_adjuster_uses_the_files_estimate() -> None:
    catalog = catalog_with(None)

    [offer] = catalog.offers_for(frozenset({SSD}))
    [rule] = catalog.shipping_rules_for(frozenset({OrderGroup("Kabum")}))

    assert offer.expected_arrival == date(2026, 12, 30)  # Fri 18th + 7 business days: 21,22,23,24,28,29,30
    assert offer.arrival_is_estimated is True
    assert (rule.fee, rule.basis) == (Money.of("45.00"), ShippingBasis.ESTIMATE)


def test_the_catalog_with_an_adjuster_uses_the_corrected_fee_and_arrival_and_stays_an_estimate() -> None:
    actuals = FakeActuals(
        {"Kabum": [RecordedShipping(Money.of(fee), days) for fee, days in (("20.00", 3), ("25.00", 4), ("35.00", 5))]}
    )
    catalog = catalog_with(RecordedShippingEstimates(actuals))

    [offer] = catalog.offers_for(frozenset({SSD}))
    [rule] = catalog.shipping_rules_for(frozenset({OrderGroup("Kabum")}))

    assert rule.fee == Money.of("25.00")
    assert rule.basis is ShippingBasis.ESTIMATE
    assert offer.expected_arrival == date(2026, 12, 24)  # 2 handling + (4 - 2) shipping = 4 business days
    assert offer.arrival_is_estimated is True


def test_the_adjustment_is_read_on_every_call_so_a_new_purchase_counts_at_once() -> None:
    by_source: dict[str, list[RecordedShipping]] = {"Kabum": []}
    catalog = catalog_with(RecordedShippingEstimates(FakeActuals(by_source)))
    [before] = catalog.shipping_rules_for(frozenset({OrderGroup("Kabum")}))

    by_source["Kabum"] = paid("10.00", "10.00", "10.00")
    [after] = catalog.shipping_rules_for(frozenset({OrderGroup("Kabum")}))

    assert (before.fee, after.fee) == (Money.of("45.00"), Money.of("10.00"))


def test_a_source_without_a_file_row_stays_without_a_rule_even_with_actuals() -> None:
    actuals = FakeActuals({"Pichau": paid("1.00", "1.00", "1.00")})
    catalog = catalog_with(RecordedShippingEstimates(actuals))

    assert catalog.shipping_rules_for(frozenset({OrderGroup("Pichau")})) == ()
