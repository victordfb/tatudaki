import dataclasses
import uuid
from datetime import datetime, timedelta
from uuid import UUID

import pytest

from cava.core.identification.application.commands.identify_product import (
    IdentifyProduct,
    ListingIdentification,
    ListingsIdentified,
    UnknownListings,
)
from cava.core.identification.application.handlers.identify_product_handler import IdentifyProductHandler
from cava.core.identification.application.handlers.listing_judge import ListingJudge
from cava.core.identification.application.ports.collected_listings import CollectedListing
from cava.core.identification.application.ports.match_decision_repository import StoredMatchDecision
from cava.core.identification.domain.match_decision import Conflict, Linked, MatchBasis, MatchDecision, Unmatched
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.identification.domain.text_match import TextMatchPolicy
from cava.core.identification.infrastructure.brand_model_text_matcher import BrandModelTextMatcher
from cava.core.identification.infrastructure.codes_product_matcher import CodesProductMatcher
from cava.core.identification.infrastructure.in_memory import (
    InMemoryCollectedListings,
    InMemoryMatchDecisionRepository,
    InMemoryProductRepository,
    InMemoryReviewItemRepository,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.result import Err, Ok

NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
HOUR = timedelta(hours=1)
EAN_1, EAN_2, UNKNOWN_EAN = "0730143314442", "4006381333931", "5901234123457"
P1 = Product(ProductId.new(), "Ryzen", ProductIdentifiers.from_texts((EAN_1,), "AMD", mpn="100-1"))
P2 = Product(ProductId.new(), "Core", ProductIdentifiers.from_texts((EAN_2,), "Intel", mpn="BX-2"))


class DatabaseDownError(Exception):
    pass


class RecordingListings(InMemoryCollectedListings):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[UUID, ProductId | None]] = []
        self.fail_next_link = False

    def link(self, listing_id: UUID, product_id: ProductId | None) -> None:
        if self.fail_next_link:
            self.fail_next_link = False
            raise DatabaseDownError
        super().link(listing_id, product_id)
        self.links.append((listing_id, product_id))


class RecordingDecisions(InMemoryMatchDecisionRepository):
    def __init__(self) -> None:
        super().__init__()
        self.saves: list[UUID] = []

    def save(self, listing_id: UUID, decision: MatchDecision, decided_at: datetime) -> None:
        super().save(listing_id, decision, decided_at)
        self.saves.append(listing_id)


class World:
    def __init__(self) -> None:
        self.products = InMemoryProductRepository()
        self.listings = RecordingListings()
        self.decisions = RecordingDecisions()
        self.clock = FakeClock(NOW)
        judge = ListingJudge(
            self.listings,
            self.products,
            CodesProductMatcher(self.products),
            BrandModelTextMatcher(self.products, TextMatchPolicy()),
            self.decisions,
            InMemoryReviewItemRepository(self.products),
            self.clock,
        )
        self.handler = IdentifyProductHandler(self.listings, judge)

    def has(self, *products: Product) -> None:
        for product in products:
            assert self.products.add(product) == Ok(None)

    def listing(
        self, gtin: str | None = None, brand: str | None = None, mpn: str | None = None, *, is_open: bool = True
    ) -> UUID:
        listing = CollectedListing(uuid.uuid7(), gtin, brand, None, mpn)
        self.listings.put(listing, is_open=is_open)
        return listing.listing_id

    def shows(self, listing_id: UUID, gtin: str | None, brand: str | None = None, mpn: str | None = None) -> None:
        """A later collection reads other codes; the link stays until the next identification."""
        known = self.listings.get(listing_id)
        assert known is not None
        self.listings.put(dataclasses.replace(known, gtin=gtin, brand=brand, mpn=mpn))

    def identify(self, *listing_ids: UUID) -> tuple[ListingIdentification, ...]:
        result = self.handler.handle(IdentifyProduct(listing_ids))
        assert isinstance(result, Ok)
        return result.value.listings

    def product_of(self, listing_id: UUID) -> ProductId | None:
        listing = self.listings.get(listing_id)
        assert listing is not None
        return listing.product_id

    def forget_writes(self) -> None:
        self.listings.links.clear()
        self.decisions.saves.clear()


@pytest.fixture
def world() -> World:
    return World()


def linked(listing_id: UUID, product: Product, basis: str = "EAN") -> ListingIdentification:
    assert basis in ("EAN", "MPN")
    return ListingIdentification(
        listing_id, "linked", product_id=product.product_id.value, basis="EAN" if basis == "EAN" else "MPN"
    )


def test_each_outcome_is_returned_stored_and_linked(world: World) -> None:
    world.has(P1, P2)
    by_ean, by_mpn = world.listing(EAN_1), world.listing(None, "amd", "1001")
    conflict, unmatched = world.listing(EAN_1, "Intel", "BX2"), world.listing(UNKNOWN_EAN)

    assert world.identify() == (
        linked(by_ean, P1),
        linked(by_mpn, P1, "MPN"),
        ListingIdentification(
            conflict, "conflict", gtin_product_id=P1.product_id.value, mpn_product_id=P2.product_id.value
        ),
        ListingIdentification(unmatched, "unmatched"),
    )

    assert [world.decisions.get(listing_id) for listing_id in (by_ean, by_mpn, conflict, unmatched)] == [
        StoredMatchDecision(Linked(P1.product_id, MatchBasis.EAN), NOW),
        StoredMatchDecision(Linked(P1.product_id, MatchBasis.MPN), NOW),
        StoredMatchDecision(Conflict(P1.product_id, P2.product_id), NOW),
        StoredMatchDecision(Unmatched(), NOW),
    ]
    assert world.listings.links == [(by_ean, P1.product_id), (by_mpn, P1.product_id)]


def test_without_ids_every_open_listing_is_judged_and_no_closed_one(world: World) -> None:
    world.has(P1)
    first, closed, second = world.listing(EAN_1), world.listing(EAN_1, is_open=False), world.listing(EAN_1)

    assert world.identify() == (linked(first, P1), linked(second, P1))

    assert world.product_of(closed) is None
    assert world.decisions.get(closed) is None


def test_with_ids_only_those_are_judged_also_a_closed_one(world: World) -> None:
    world.has(P1)
    asked, other, closed = world.listing(EAN_1), world.listing(EAN_1), world.listing(EAN_1, is_open=False)

    assert world.identify(closed, asked) == (linked(closed, P1), linked(asked, P1))

    assert world.product_of(other) is None
    assert world.decisions.get(other) is None


def test_an_unknown_id_is_an_error_and_nothing_changes(world: World) -> None:
    world.has(P1)
    known, unknown, another = world.listing(EAN_1), uuid.uuid7(), uuid.uuid7()

    result = world.handler.handle(IdentifyProduct((unknown, known, another, unknown)))

    assert result == Err(UnknownListings((unknown, another)))
    assert UnknownListings((unknown, another)).message == f"unknown listings: {unknown}, {another}"
    assert (world.decisions.saves, world.listings.links) == ([], [])


def test_an_id_given_twice_is_judged_once(world: World) -> None:
    world.has(P1)
    listing_id = world.listing(EAN_1)

    assert world.identify(listing_id, listing_id) == (linked(listing_id, P1),)
    assert world.decisions.saves == [listing_id]


def test_no_open_listing_is_a_success(world: World) -> None:
    world.listing(EAN_1, is_open=False)

    assert world.handler.handle(IdentifyProduct()) == Ok(ListingsIdentified(()))


def test_without_products_every_listing_is_unmatched(world: World) -> None:
    ids = world.listing(EAN_1), world.listing(None, "AMD", "100-1"), world.listing()

    assert world.identify() == tuple(ListingIdentification(listing_id, "unmatched") for listing_id in ids)
    assert world.listings.links == []


def test_a_second_run_with_nothing_changed_writes_nothing(world: World) -> None:
    world.has(P1, P2)
    ids = world.listing(EAN_1), world.listing(EAN_1, "Intel", "BX-2"), world.listing()
    first = world.identify()
    world.forget_writes()
    world.clock.advance(HOUR)

    assert world.identify() == first

    assert (world.decisions.saves, world.listings.links) == ([], [])
    stored = [world.decisions.get(listing_id) for listing_id in ids]
    assert [decision.decided_at for decision in stored if decision is not None] == [NOW] * 3


def test_a_listing_follows_its_codes(world: World) -> None:
    world.has(P1, P2)
    listing_id = world.listing(EAN_1)
    world.identify()

    world.shows(listing_id, EAN_2)
    assert world.identify() == (linked(listing_id, P2),)
    assert world.product_of(listing_id) == P2.product_id

    world.shows(listing_id, EAN_2, "AMD", "100-1")
    assert [entry.outcome for entry in world.identify()] == ["conflict"]
    assert world.product_of(listing_id) is None

    world.shows(listing_id, EAN_1)
    assert world.identify() == (linked(listing_id, P1),)

    world.shows(listing_id, UNKNOWN_EAN)
    assert [entry.outcome for entry in world.identify()] == ["unmatched"]
    assert world.product_of(listing_id) is None


def test_the_decision_time_changes_when_only_the_basis_does(world: World) -> None:
    world.has(P1)
    listing_id = world.listing(EAN_1)
    world.identify()
    world.forget_writes()
    world.clock.advance(HOUR)
    world.shows(listing_id, UNKNOWN_EAN, "AMD", "100-1")

    assert world.identify() == (linked(listing_id, P1, "MPN"),)

    assert world.decisions.get(listing_id) == StoredMatchDecision(Linked(P1.product_id, MatchBasis.MPN), NOW + HOUR)
    assert world.listings.links == []  # still the same product


def test_a_product_added_later_finds_the_older_listing(world: World) -> None:
    listing_id = world.listing(EAN_1)
    world.identify()

    world.has(P1)

    assert world.identify() == (linked(listing_id, P1),)
    assert world.product_of(listing_id) == P1.product_id


def test_a_closed_listing_keeps_its_link(world: World) -> None:
    world.has(P1)
    listing_id = world.listing(EAN_1)
    world.identify()
    known = world.listings.get(listing_id)
    assert known is not None
    world.listings.put(dataclasses.replace(known, gtin=UNKNOWN_EAN), is_open=False)

    assert world.identify() == ()
    assert world.product_of(listing_id) == P1.product_id

    world.listings.put(dataclasses.replace(known, gtin=UNKNOWN_EAN))  # reopened
    assert [entry.outcome for entry in world.identify()] == ["unmatched"]
    assert world.product_of(listing_id) is None


@pytest.mark.parametrize("unlink", [False, True])
def test_a_link_that_failed_is_written_by_the_next_run(world: World, unlink: bool) -> None:
    world.has(P1)
    listing_id = world.listing(EAN_1)
    if unlink:
        world.identify()
        world.shows(listing_id, UNKNOWN_EAN)
    world.listings.fail_next_link = True

    with pytest.raises(DatabaseDownError):  # a database error propagates
        world.identify()
    assert world.product_of(listing_id) == (P1.product_id if unlink else None)
    assert world.decisions.get(listing_id) is not None  # the decision comes first
    world.forget_writes()

    world.identify()

    expected = None if unlink else P1.product_id
    assert world.product_of(listing_id) == expected
    assert (world.decisions.saves, world.listings.links) == ([], [(listing_id, expected)])
