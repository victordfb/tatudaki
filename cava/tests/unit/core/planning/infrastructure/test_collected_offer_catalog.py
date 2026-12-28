import dataclasses
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from uuid import UUID

import pytest

from cava.core.collection.domain.collection_run import CollectionRun, CollectionRunId
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import Condition as ListingCondition
from cava.core.collection.domain.listing_details import Seller
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.domain.source_health import SourceHealth
from cava.core.collection.infrastructure.in_memory import InMemoryListingRepository, InMemorySourceHealthRepository
from cava.core.identification.domain.match_decision import MatchBasis
from cava.core.identification.domain.product import ProductId as IdentifiedProductId
from cava.core.identification.domain.review_item import (
    AnswerKind,
    JudgedCodes,
    ReviewAnswer,
    ReviewCandidate,
    ReviewItem,
)
from cava.core.identification.infrastructure.in_memory import InMemoryProductRepository, InMemoryReviewItemRepository
from cava.core.planning.domain.offer import Offer, OfferId, ShippingRule
from cava.core.planning.domain.plan_problem import (
    MissingShippingRules,
    PlanProblem,
    UnfulfillableLine,
    UnfulfillableReason,
)
from cava.core.planning.domain.shopping_list import Line
from cava.core.planning.domain.source_shipping import SourceShippingRate
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, ProductId, Quantity
from cava.core.planning.infrastructure.collected_offer_catalog import CollectedOfferCatalog
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE)
A_DAY, A_SECOND = timedelta(hours=24), timedelta(seconds=1)
KABUM, PICHAU, MERCADO_LIVRE = (
    Source(SourceId("kabum"), "Kabum"),
    Source(SourceId("pichau"), "Pichau"),
    Source(SourceId("mercado-livre"), "Mercado Livre"),
)
SOURCES = (KABUM, PICHAU, MERCADO_LIVRE)
FREE_EVERYWHERE = tuple(SourceShippingRate(source.name, Money.zero()) for source in SOURCES)
IDENTIFIED_SSD, IDENTIFIED_GPU, IDENTIFIED_CABLE = (IdentifiedProductId(UUID(int=number)) for number in (1, 2, 3))
SSD, GPU, CABLE = (ProductId(str(product.value)) for product in (IDENTIFIED_SSD, IDENTIFIED_GPU, IDENTIFIED_CABLE))
CONFLICT = (
    ReviewCandidate(IDENTIFIED_SSD, MatchBasis.EAN),
    ReviewCandidate(IDENTIFIED_GPU, MatchBasis.MPN),
)
CARD, PIX = PaymentMethod.CARD, PaymentMethod.PIX


def brl(amount: str | None) -> Money | None:
    return None if amount is None else Money.of(amount)


class CollectedData:
    """What collection and identification stored, in memory."""

    def __init__(self) -> None:
        self.listings = InMemoryListingRepository()
        self.source_health = InMemorySourceHealthRepository()
        self.review_items = InMemoryReviewItemRepository(InMemoryProductRepository())

    def add_listing(
        self,
        source: Source = KABUM,
        product: ProductId | None = SSD,
        *,
        seller: Seller | None = None,
        condition: ListingCondition = ListingCondition.NEW,
        limit: int | None = None,
    ) -> Listing:
        listing_id = ListingId.new()
        listing = Listing(
            listing_id=listing_id,
            source_id=source.source_id,
            external_id=str(listing_id.value),
            seller=seller or Seller(source.source_id.value, f"{source.name}!"),
            url="https://shop.example/1",
            title="Part",
            condition=condition,
            per_customer_limit=limit,
            product_id=None if product is None else product.value,
        )
        self.listings.save(listing)
        return listing

    def see(
        self,
        listing: Listing,
        card: str | None = "300.00",
        pix: str | None = None,
        *,
        stock: int | None = None,
        ago: timedelta = timedelta(hours=1),
        suspect: bool = False,
    ) -> None:
        snapshot = PriceSnapshot(
            listing.listing_id, CollectionRunId.new(), brl(card), brl(pix), stock, NOW - ago, suspect
        )
        self.listings.record(listing, snapshot)

    def add_seen_listing(self, source: Source = KABUM, product: ProductId | None = SSD) -> Listing:
        listing = self.add_listing(source, product)
        self.see(listing)
        return listing

    def ask_about(self, listing: Listing, *candidates: ReviewCandidate) -> ReviewItem:
        item = ReviewItem.opened(listing.listing_id.value, JudgedCodes(), candidates, NOW)
        self.review_items.save(item)
        return item

    def end_run(self, source: Source, failure: FailureKind | None = None) -> None:
        run = CollectionRun.start(source.source_id, NOW)
        read = run.read_succeeded() if failure is None else run.read_failed(ConnectorFailure(failure, "why"))
        previous = self.source_health.get(source.source_id)
        health = SourceHealth.after(read.finish(NOW), 1 if failure is None else 0, previous)
        assert health is not None
        self.source_health.save(health)

    def catalog(
        self, rates: Iterable[SourceShippingRate] = FREE_EVERYWHERE, sources: Iterable[Source] = SOURCES
    ) -> CollectedOfferCatalog:
        return CollectedOfferCatalog(self.listings, self.source_health, self.review_items, sources, rates)

    def offers(self, *products: ProductId) -> tuple[Offer, ...]:
        return self.catalog().offers_for(frozenset(products or {SSD}))

    def awaiting_review(self, *products: ProductId) -> int:
        return self.catalog().listings_awaiting_review_for(frozenset(products))

    def build_problem(
        self,
        *,
        used_allowed: bool = False,
        include_stale: bool = False,
        deadline: date | None = None,
        planned_at: datetime = NOW,
        units: int = 1,
        rates: Iterable[SourceShippingRate] = FREE_EVERYWHERE,
    ) -> Result[PlanProblem, MissingShippingRules]:
        """One line of the SSD, built from the catalog as `CreateBuyPlanHandler` does."""
        catalog = self.catalog(rates)
        offers = catalog.offers_for(frozenset({SSD}))
        groups = frozenset(offer.order_group for offer in offers)
        return PlanProblem.build(
            [Line(1, "SSD", Quantity(units), (SSD,), used_allowed=used_allowed, refs=())],
            offers,
            catalog.shipping_rules_for(groups),
            catalog.pix_rules_for(frozenset(group.source for group in groups)),
            planned_at=planned_at,
            failing_sources=catalog.failing_sources_for(frozenset(group.source for group in groups)),
            include_stale=include_stale,
            deadline=deadline,
        )

    def problem(self, **options: bool | date | None) -> PlanProblem:
        built = self.build_problem(**options)  # type: ignore[arg-type]
        assert isinstance(built, Ok)
        return built.value


@pytest.fixture
def data() -> CollectedData:
    return CollectedData()


def ids_of(offers: Iterable[Offer]) -> list[str]:
    return [offer.offer_id.value for offer in offers]


def id_of(listing: Listing) -> str:
    return str(listing.listing_id.value)


def reason_of(problem: PlanProblem) -> UnfulfillableReason:
    [line] = problem.unfulfillable_lines
    assert isinstance(line, UnfulfillableLine)
    return line.reason


# R1: offers


def test_a_linked_open_listing_gives_one_offer_with_everything_known(data: CollectedData) -> None:
    listing = data.add_listing(limit=2)
    data.see(listing, "299.90", "269.91", stock=5, ago=timedelta(hours=3))

    assert data.offers() == (
        Offer(
            offer_id=OfferId(id_of(listing)),
            product_id=SSD,
            order_group=OrderGroup("Kabum"),
            condition=Condition.NEW,
            unit_prices=frozendict({CARD: Money.of("299.90"), PIX: Money.of("269.91")}),
            stock=5,
            per_customer_limit=2,
            seen_at=NOW - timedelta(hours=3),
            expected_arrival=None,
        ),
    )


@pytest.mark.parametrize(
    ("stock", "limit", "units"), [(5, 2, 2), (2, 5, 2), (5, None, 5), (None, 2, 2), (None, None, None)]
)
def test_the_available_units_are_the_smallest_known_bound(
    data: CollectedData, stock: int | None, limit: int | None, units: int | None
) -> None:
    data.see(data.add_listing(limit=limit), stock=stock)

    [offer] = data.offers()

    assert (offer.stock, offer.per_customer_limit, offer.available_units) == (stock, limit, units)


def test_the_offers_are_those_of_the_requested_products_oldest_listing_first(data: CollectedData) -> None:
    listings = [data.add_seen_listing(source, product) for source, product in ((PICHAU, SSD), (KABUM, GPU))]
    listings.append(data.add_seen_listing(MERCADO_LIVRE, SSD))
    data.add_seen_listing(KABUM, CABLE)

    offers = data.offers(SSD, GPU)

    assert ids_of(offers) == [id_of(listing) for listing in listings]
    assert [offer.product_id for offer in offers] == [SSD, GPU, SSD]


def test_no_product_asked_for_gives_nothing(data: CollectedData) -> None:
    data.add_seen_listing()
    data.add_seen_listing(product=None)

    assert data.catalog().offers_for(frozenset()) == ()
    assert data.awaiting_review() == 0


@pytest.mark.parametrize(
    "candidates",
    [None, CONFLICT, (ReviewCandidate(IDENTIFIED_SSD, MatchBasis.TEXT, 80),)],
    ids=["none", "codes", "text"],
)
def test_a_listing_without_a_product_gives_no_offer(
    data: CollectedData, candidates: tuple[ReviewCandidate, ...] | None
) -> None:
    listing = data.add_seen_listing(product=None)
    if candidates is not None:
        data.ask_about(listing, *candidates)

    assert data.offers(SSD, GPU) == ()
    assert reason_of(data.problem(include_stale=True)) is UnfulfillableReason.NO_OFFERS


def test_a_closed_listing_gives_no_offer_until_it_reopens(data: CollectedData) -> None:
    listing = data.add_seen_listing()
    data.listings.save(listing.closed(NOW))

    assert data.offers() == ()
    assert data.problem(include_stale=True).offers == ()

    data.see(dataclasses.replace(listing, closed_at=None), "310.00", ago=timedelta())

    [offer] = data.offers()
    assert (offer.offer_id.value, offer.unit_prices[CARD]) == (id_of(listing), Money.of("310.00"))


def test_a_source_that_is_no_longer_registered_gives_no_offer(data: CollectedData) -> None:
    data.add_seen_listing(PICHAU)
    kept = data.add_seen_listing(KABUM)

    catalog = data.catalog((), (KABUM,))

    assert ids_of(catalog.offers_for(frozenset({SSD}))) == [id_of(kept)]


@pytest.mark.parametrize(("card", "pix", "method"), [("300.00", None, CARD), (None, "270.00", PIX)])
def test_an_offer_has_only_the_prices_the_page_shows(
    data: CollectedData, card: str | None, pix: str | None, method: PaymentMethod
) -> None:
    data.see(data.add_listing(), card, pix)

    [offer] = data.problem().offers  # after the source's PIX rules, which do not exist

    assert offer.unit_prices == {method: Money.of(card or pix or "")}


def test_there_are_no_pix_percentage_rules(data: CollectedData) -> None:
    assert data.catalog().pix_rules_for(frozenset(source.name for source in SOURCES)) == ()


@pytest.mark.parametrize("condition", list(ListingCondition))
def test_only_a_new_listing_serves_a_line_that_wants_new_items(
    data: CollectedData, condition: ListingCondition
) -> None:
    data.see(data.add_listing(condition=condition))

    [offer] = data.offers()

    assert offer.condition.value == condition.value
    assert len(data.problem(used_allowed=True).offers) == 1
    assert len(data.problem().offers) == (1 if condition is ListingCondition.NEW else 0)


@pytest.mark.parametrize(("stock", "limit"), [(0, None), (None, 0)])
def test_an_item_that_cannot_be_bought_is_not_a_candidate(
    data: CollectedData, stock: int | None, limit: int | None
) -> None:
    data.see(data.add_listing(limit=limit), stock=stock)

    assert reason_of(data.problem()) is UnfulfillableReason.NO_OFFERS


@pytest.mark.parametrize("text", ["ssd-1tb", IDENTIFIED_SSD.value.hex, "{" + SSD.value + "}"])
def test_a_product_id_that_identification_cannot_have_gives_nothing_and_no_error(
    data: CollectedData, text: str
) -> None:
    data.add_seen_listing()
    data.ask_about(data.add_seen_listing(product=None), *CONFLICT)

    assert data.offers(ProductId(text)) == ()
    assert data.awaiting_review(ProductId(text)) == 0
    assert data.awaiting_review(ProductId(text), SSD) == 1


# R2: freshness


def test_an_offer_is_used_until_it_is_exactly_24_hours_old(data: CollectedData) -> None:
    listing = data.add_listing()
    data.see(listing, ago=A_DAY)

    assert ids_of(data.problem().offers) == [id_of(listing)]
    later = data.problem(planned_at=NOW + A_SECOND)
    assert later.offers == ()
    assert reason_of(later) is UnfulfillableReason.ONLY_STALE_OFFERS
    assert len(data.problem(planned_at=NOW + A_SECOND, include_stale=True).stale_offer_ids) == 1


@pytest.mark.parametrize(
    ("runs", "failing"),
    [
        ((), False),
        ((None,), False),
        ((None, FailureKind.TIMEOUT), True),
        ((None, FailureKind.TIMEOUT, FailureKind.HUMAN_CHECK), True),
        ((None, FailureKind.HUMAN_CHECK), False),
        ((None, FailureKind.TIMEOUT, None), False),
    ],
    ids=["never read", "healthy", "failing", "blocked while failing", "blocked while healthy", "recovered"],
)
def test_the_offers_of_a_failing_source_are_stale(
    data: CollectedData, runs: tuple[FailureKind | None, ...], failing: bool
) -> None:
    listing = data.add_seen_listing(MERCADO_LIVRE)
    for failure in runs:
        data.end_run(MERCADO_LIVRE, failure)

    names = frozenset(source.name for source in SOURCES)
    assert data.catalog().failing_sources_for(names) == ({"Mercado Livre"} if failing else set())
    assert data.catalog().failing_sources_for(frozenset({"Kabum"})) == set()
    assert ids_of(data.problem().offers) == ([] if failing else [id_of(listing)])
    with_stale = data.problem(include_stale=True)
    assert ids_of(with_stale.offers) == [id_of(listing)]
    assert with_stale.stale_offer_ids == ({OfferId(id_of(listing))} if failing else set())


def test_the_offers_of_a_source_blocked_while_healthy_last_24_hours(data: CollectedData) -> None:
    data.see(data.add_listing(MERCADO_LIVRE), ago=A_DAY)
    data.end_run(MERCADO_LIVRE)
    data.end_run(MERCADO_LIVRE, FailureKind.HUMAN_CHECK)

    assert len(data.problem().offers) == 1
    assert data.problem(planned_at=NOW + A_SECOND).offers == ()


# R3: suspect snapshots


@pytest.mark.parametrize("suspects", [1, 3])
def test_suspect_snapshots_are_skipped_and_nothing_of_them_is_used(data: CollectedData, suspects: int) -> None:
    listing = data.add_listing()
    data.see(listing, "310.00", stock=9, ago=timedelta(hours=20))
    data.see(listing, "300.00", "270.00", stock=4, ago=timedelta(hours=10))
    for number in range(suspects):
        data.see(listing, "30.00", "27.00", stock=1, ago=timedelta(hours=number + 1), suspect=True)

    [offer] = data.offers()

    assert offer.unit_prices == {CARD: Money.of("300.00"), PIX: Money.of("270.00")}
    assert (offer.stock, offer.seen_at) == (4, NOW - timedelta(hours=10))


def test_a_valid_snapshot_after_a_suspect_one_is_used(data: CollectedData) -> None:
    listing = data.add_listing()
    data.see(listing, "30.00", ago=timedelta(hours=2), suspect=True)
    data.see(listing, "305.00", ago=timedelta(hours=1))

    assert [offer.unit_prices[CARD] for offer in data.offers()] == [Money.of("305.00")]


def test_the_previous_valid_snapshot_can_be_stale(data: CollectedData) -> None:
    listing = data.add_listing()
    data.see(listing, ago=A_DAY + A_SECOND)
    data.see(listing, "30.00", suspect=True)

    assert reason_of(data.problem()) is UnfulfillableReason.ONLY_STALE_OFFERS
    [offer] = data.problem(include_stale=True).offers
    assert offer.unit_prices == {CARD: Money.of("300.00")}


def test_a_listing_with_only_suspect_snapshots_gives_no_offer(data: CollectedData) -> None:
    listing = data.add_listing()
    data.see(listing, suspect=True)
    data.see(listing, ago=timedelta(hours=2), suspect=True)

    assert data.offers() == ()
    assert reason_of(data.problem(include_stale=True)) is UnfulfillableReason.NO_OFFERS


@pytest.mark.parametrize("then_suspect", [False, True])
def test_a_sold_out_listing_without_a_price_does_not_go_back_to_an_older_one(
    data: CollectedData, then_suspect: bool
) -> None:
    listing = data.add_listing()
    data.see(listing, ago=timedelta(hours=3))
    data.see(listing, None, stock=0, ago=timedelta(hours=2))
    if then_suspect:
        data.see(listing, "30.00", ago=timedelta(hours=1), suspect=True)

    assert data.offers() == ()


def test_a_linked_listing_without_snapshots_gives_no_offer(data: CollectedData) -> None:
    data.add_listing()

    assert data.offers() == ()


# R4: listings awaiting review


@pytest.mark.parametrize(
    ("planned", "count"),
    [((SSD,), 1), ((GPU,), 1), ((SSD, GPU), 1), ((SSD, CABLE), 1), ((CABLE,), 0)],
    ids=["by EAN", "by MPN", "both", "with another", "neither"],
)
def test_a_listing_with_planned_candidates_counts_once(
    data: CollectedData, planned: tuple[ProductId, ...], count: int
) -> None:
    data.ask_about(data.add_seen_listing(product=None), *CONFLICT)

    assert data.awaiting_review(*planned) == count


def test_every_open_item_counts_however_old_or_sold_out(data: CollectedData) -> None:
    old, sold_out, unseen = (data.add_listing(MERCADO_LIVRE, None) for _ in range(3))
    data.see(old, ago=timedelta(days=30))
    data.see(sold_out, None, stock=0)
    for listing in (old, sold_out, unseen):
        data.ask_about(listing, *CONFLICT)

    assert data.awaiting_review(SSD) == 3


@pytest.mark.parametrize("reason", [MatchBasis.TEXT, MatchBasis.ANSWER])
def test_a_candidate_counts_whatever_its_reason(data: CollectedData, reason: MatchBasis) -> None:
    similarity = 80 if reason is MatchBasis.TEXT else None
    data.ask_about(data.add_seen_listing(product=None), ReviewCandidate(IDENTIFIED_SSD, reason, similarity))

    assert (data.awaiting_review(SSD), data.awaiting_review(GPU)) == (1, 0)


def test_what_needs_no_decision_does_not_count(data: CollectedData) -> None:
    data.add_seen_listing(product=None)  # nothing was asked
    data.ask_about(data.add_seen_listing(product=None))  # no candidate at all
    closed = data.add_seen_listing(product=None)
    data.ask_about(closed, *CONFLICT)
    data.listings.save(closed.closed(NOW))
    for answered in (True, False):
        item = data.ask_about(data.add_seen_listing(product=None), *CONFLICT)
        ignore = ReviewAnswer(AnswerKind.IGNORE)
        data.review_items.save(item.answered(ignore, NOW) if answered else item.withdrawn(NOW))
    data.review_items.save(ReviewItem.opened(UUID(int=99), JudgedCodes(), CONFLICT, NOW))  # its listing is gone

    assert data.awaiting_review(SSD, GPU) == 0


def test_a_listing_whose_old_link_was_not_removed_yet_still_gives_its_offer(data: CollectedData) -> None:
    listing = data.add_seen_listing()
    data.ask_about(listing, *CONFLICT)

    assert ids_of(data.offers()) == [id_of(listing)]
    assert data.awaiting_review(SSD, GPU) == 0


# R5: sellers and shipping


def test_each_order_group_of_a_source_gets_its_fee_and_threshold(data: CollectedData) -> None:
    kabum = OrderGroup("Kabum")
    one, two = OrderGroup("Mercado Livre", "Loja A"), OrderGroup("Mercado Livre", "Loja B")
    fee, threshold = Money.of("19.90"), Money.of("199.00")
    catalog = data.catalog(
        [SourceShippingRate("Mercado Livre", fee, threshold), SourceShippingRate("Kabum", Money.of("25.00"))]
    )

    rules = catalog.shipping_rules_for(frozenset({two, kabum, OrderGroup("Pichau"), one}))

    assert rules == (
        ShippingRule(kabum, Money.of("25.00")),
        ShippingRule(one, fee, threshold),
        ShippingRule(two, fee, threshold),
    )


def test_a_source_without_a_rate_is_refused_only_when_it_could_be_bought_from(data: CollectedData) -> None:
    pichau = data.add_listing(PICHAU)
    data.see(pichau)
    only_kabum = [SourceShippingRate("Kabum", Money.zero())]

    assert data.build_problem(rates=only_kabum) == Err(MissingShippingRules((OrderGroup("Pichau"),)))

    built = data.build_problem(rates=only_kabum, planned_at=NOW + A_DAY)
    assert isinstance(built, Ok)
    assert reason_of(built.value) is UnfulfillableReason.ONLY_STALE_OFFERS


def groups_by_listing(data: CollectedData) -> dict[str, OrderGroup]:
    return {offer.offer_id.value: offer.order_group for offer in data.offers()}


def test_the_source_itself_has_no_seller_and_another_seller_has_its_public_name(data: CollectedData) -> None:
    own = data.add_seen_listing()
    other = data.add_listing(seller=Seller("77", "Loja X"))
    data.see(other)

    assert groups_by_listing(data) == {
        id_of(own): OrderGroup("Kabum"),
        id_of(other): OrderGroup("Kabum", "Loja X"),
    }


def test_sellers_with_the_same_name_are_told_apart_by_id_only_within_a_source(data: CollectedData) -> None:
    cases = [
        (MERCADO_LIVRE, "123", "Loja X", "Loja X (123)"),
        (MERCADO_LIVRE, "123", "Loja X", "Loja X (123)"),  # a second listing of the same seller
        (MERCADO_LIVRE, "456", "Loja X", "Loja X (456)"),
        (MERCADO_LIVRE, "789", "Loja Y", "Loja Y"),
        (KABUM, "123", "Loja X", "Loja X"),
    ]
    expected = {}
    for source, seller_id, name, group_seller in cases:
        listing = data.add_listing(source, seller=Seller(seller_id, name))
        data.see(listing)
        expected[id_of(listing)] = OrderGroup(source.name, group_seller)

    assert groups_by_listing(data) == expected


def test_a_seller_with_two_listings_or_a_namesake_without_an_offer_keeps_its_plain_name(data: CollectedData) -> None:
    for _ in range(2):
        data.see(data.add_listing(MERCADO_LIVRE, seller=Seller("123", "Loja X")))
    data.add_listing(MERCADO_LIVRE, seller=Seller("456", "Loja X"))  # never seen
    data.see(data.add_listing(MERCADO_LIVRE, GPU, seller=Seller("789", "Loja X")))  # of another product

    assert set(groups_by_listing(data).values()) == {OrderGroup("Mercado Livre", "Loja X")}


def test_with_a_deadline_collected_offers_have_no_arrival_date(data: CollectedData) -> None:
    data.add_seen_listing()

    assert reason_of(data.problem(deadline=date(2027, 1, 15))) is UnfulfillableReason.ONLY_UNDATED_OFFERS


def test_two_rates_for_a_source_or_one_for_an_unknown_source_are_refused(data: CollectedData) -> None:
    kabum, terabyte = SourceShippingRate("Kabum", Money.zero()), SourceShippingRate("Terabyte", Money.zero())

    with pytest.raises(ValueError, match="two shipping rates for Kabum"):
        data.catalog([kabum, SourceShippingRate("Kabum", Money.of("10.00"))])
    with pytest.raises(ValueError, match="unknown source Terabyte"):
        data.catalog([kabum, terabyte])
    with pytest.raises(ValueError, match="unknown source kabum"):
        data.catalog([SourceShippingRate("kabum", Money.zero())])  # the id is not the display name


@pytest.mark.parametrize(
    ("source", "fee", "threshold"),
    [(" ", "10.00", None), ("Kabum", "-0.01", None), ("Kabum", "10.00", "0.00"), ("Kabum", "10.00", "-1.00")],
)
def test_a_wrong_rate_is_refused_when_it_is_written(source: str, fee: str, threshold: str | None) -> None:
    with pytest.raises(ValueError, match=r"blank|negative|positive"):
        SourceShippingRate(source, Money.of(fee), brl(threshold))
