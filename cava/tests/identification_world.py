import dataclasses
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Literal
from uuid import UUID

from cava.core.identification.application.commands.answer_review_item import AnswerReviewItem, AnswerReviewItemError
from cava.core.identification.application.commands.identify_product import IdentifyProduct, ListingIdentification
from cava.core.identification.application.handlers.answer_review_item_handler import AnswerReviewItemHandler
from cava.core.identification.application.handlers.identify_product_handler import IdentifyProductHandler
from cava.core.identification.application.handlers.list_review_items_handler import ListReviewItemsHandler
from cava.core.identification.application.handlers.listing_judge import ListingJudge
from cava.core.identification.application.ports.collected_listings import CollectedListing
from cava.core.identification.application.ports.product_repository import CodeAlreadyTaken
from cava.core.identification.application.queries.list_review_items import ListReviewItems, ReviewItemView
from cava.core.identification.domain.match_decision import MatchDecision
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.identification.domain.review_item import ReviewItem, ReviewItemId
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
from cava.core.shared_kernel.result import Ok, Result

NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)

type Write = Literal["item", "decision", "link"]
type Answer = Literal["same", "different", "new", "ignore"]
type Read = Literal["item by id", "open item", "latest answer", "open items", "open listings", "products"]
type AnswerStep = Literal["before the answer is stored", "after the answer is stored"]
type Step = Read | Write | AnswerStep


class DatabaseDownError(Exception):
    pass


class Meanwhile:
    """What someone else does at the next step of a kind, once: right after it, unless its name says before."""

    def __init__(self) -> None:
        self._actions: dict[Step, Callable[[], object]] = {}

    def after(self, step: Step, action: Callable[[], object]) -> None:
        self._actions[step] = action

    def passed(self, step: Step) -> None:
        action = self._actions.pop(step, None)
        if action is not None:
            action()

    @property
    def is_over(self) -> bool:
        return not self._actions


class Writes:
    """The writes in their order; the next one of a kind can be made to fail."""

    def __init__(self, meanwhile: Meanwhile) -> None:
        self.done: list[Write] = []
        self.failing: Write | None = None
        self.meanwhile = meanwhile

    def run(self, kind: Write, write: Callable[[], None]) -> None:
        if self.failing == kind:
            self.failing = None
            raise DatabaseDownError(kind)
        write()
        self.done.append(kind)
        self.meanwhile.passed(kind)


class RecordingListings(InMemoryCollectedListings):
    def __init__(self, writes: Writes) -> None:
        super().__init__()
        self._writes = writes

    def link(self, listing_id: UUID, product_id: ProductId | None) -> None:
        self._writes.run("link", lambda: super(RecordingListings, self).link(listing_id, product_id))

    def open_listings(self) -> tuple[CollectedListing, ...]:
        found = super().open_listings()
        self._writes.meanwhile.passed("open listings")
        return found


class RecordingDecisions(InMemoryMatchDecisionRepository):
    def __init__(self, writes: Writes) -> None:
        super().__init__()
        self._writes = writes

    def save(self, listing_id: UUID, decision: MatchDecision, decided_at: datetime) -> None:
        self._writes.run("decision", lambda: super(RecordingDecisions, self).save(listing_id, decision, decided_at))


class RecordingReviewItems(InMemoryReviewItemRepository):
    def __init__(self, products: InMemoryProductRepository, writes: Writes) -> None:
        super().__init__(products)
        self._writes = writes

    def save(self, item: ReviewItem) -> None:
        self._writes.run("item", lambda: super(RecordingReviewItems, self).save(item))

    def save_answer(self, item: ReviewItem, new_product: Product | None = None) -> Result[None, CodeAlreadyTaken]:
        self._writes.meanwhile.passed("before the answer is stored")
        saved = super().save_answer(item, new_product)
        self._writes.meanwhile.passed("after the answer is stored")
        return saved

    def get(self, item_id: ReviewItemId) -> ReviewItem | None:
        found = super().get(item_id)
        self._writes.meanwhile.passed("item by id")
        return found

    def open_item_of(self, listing_id: UUID) -> ReviewItem | None:
        found = super().open_item_of(listing_id)
        self._writes.meanwhile.passed("open item")
        return found

    def latest_answered_of(self, listing_id: UUID) -> ReviewItem | None:
        found = super().latest_answered_of(listing_id)
        self._writes.meanwhile.passed("latest answer")
        return found

    def open_items(self) -> tuple[ReviewItem, ...]:
        found = super().open_items()
        self._writes.meanwhile.passed("open items")
        return found


class CountingProducts(InMemoryProductRepository):
    def __init__(self, meanwhile: Meanwhile) -> None:
        super().__init__()
        self.full_reads = 0
        self._meanwhile = meanwhile

    def all(self) -> tuple[Product, ...]:
        self.full_reads += 1
        found = super().all()
        self._meanwhile.passed("products")
        return found


class IdentificationWorld:
    """The identification handlers over memory."""

    def __init__(self, policy: TextMatchPolicy | None = None) -> None:
        self.meanwhile = Meanwhile()
        self.writes = Writes(self.meanwhile)
        self.clock = FakeClock(NOW)
        self.products = CountingProducts(self.meanwhile)
        self.listings = RecordingListings(self.writes)
        self.decisions = RecordingDecisions(self.writes)
        self.review_items = RecordingReviewItems(self.products, self.writes)
        judge = ListingJudge(
            self.listings,
            self.products,
            CodesProductMatcher(self.products),
            BrandModelTextMatcher(self.products, policy or TextMatchPolicy()),
            self.decisions,
            self.review_items,
            self.clock,
        )
        self._identify = IdentifyProductHandler(self.listings, judge)
        self._answer = AnswerReviewItemHandler(self.review_items, self.products, self.listings, judge, self.clock)
        self._queue = ListReviewItemsHandler(self.review_items, self.listings, self.products)

    def product(
        self,
        name: str,
        *gtins: str,
        brand: str | None = None,
        model: str | None = None,
        mpn: str | None = None,
    ) -> ProductId:
        product = Product(ProductId.new(), name, ProductIdentifiers.from_texts(gtins, brand, model, mpn))
        added: Result[None, CodeAlreadyTaken] = self.products.add(product)
        assert added == Ok(None)
        return product.product_id

    def listing(
        self,
        title: str,
        gtin: str | None = None,
        *,
        brand: str | None = None,
        model: str | None = None,
        mpn: str | None = None,
        is_open: bool = True,
    ) -> UUID:
        listing_id = uuid.uuid7()
        listing = CollectedListing(
            listing_id, gtin, brand, model, mpn, None, title, f"https://shop.example/{listing_id}", "kabum"
        )
        self.listings.put(listing, is_open=is_open)
        return listing_id

    def seen(self, listing_id: UUID) -> CollectedListing:
        listing = self.listings.get(listing_id)
        assert listing is not None
        return listing

    def shows(self, listing_id: UUID, **changes: str | None) -> None:
        """What a later collection reads; it reopens the listing, whose link stays until the next identification."""
        self.listings.put(dataclasses.replace(self.seen(listing_id), **changes))  # type: ignore[arg-type]

    def close(self, listing_id: UUID) -> None:
        self.listings.put(self.seen(listing_id), is_open=False)

    def identify(self, *listing_ids: UUID) -> tuple[ListingIdentification, ...]:
        result = self._identify.handle(IdentifyProduct(listing_ids))
        assert isinstance(result, Ok)
        return result.value.listings

    def outcome_of(self, listing_id: UUID) -> str:
        """Of a new run, after checking that the result, the stored decision and the link agree."""
        [entry] = self.identify(listing_id)
        linked = self.seen(listing_id).product_id
        assert entry.product_id == (None if linked is None else linked.value)
        assert (entry.outcome == "linked") == (linked is not None)
        assert self.decisions.get(listing_id) is not None
        return entry.outcome if entry.basis is None else f"{entry.outcome} by {entry.basis}"

    def open_item(self, listing_id: UUID) -> ReviewItem:
        item = self.review_items.open_item_of(listing_id)
        assert item is not None
        return item

    def reasons(self, listing_id: UUID) -> dict[ProductId, str]:
        return {candidate.product_id: candidate.reason.value for candidate in self.open_item(listing_id).candidates}

    def answer(
        self, item: ReviewItem, answer: Answer, product: ProductId | None = None
    ) -> Result[ListingIdentification, AnswerReviewItemError]:
        product_id = None if product is None else product.value
        return self._answer.handle(AnswerReviewItem(item.item_id.value, answer, product_id))

    def answered(self, listing_id: UUID, answer: Answer, product: ProductId | None = None) -> ListingIdentification:
        """Answers the listing's open item, which must be accepted."""
        result = self.answer(self.open_item(listing_id), answer, product)
        assert isinstance(result, Ok), result
        assert self.review_items.open_item_of(listing_id) is None
        return result.value

    def queue(self) -> tuple[ReviewItemView, ...]:
        result = self._queue.handle(ListReviewItems())
        assert isinstance(result, Ok)
        return result.value
