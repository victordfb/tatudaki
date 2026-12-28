import dataclasses

from cava.core.identification.application.commands.answer_review_item import (
    AnswerReviewItem,
    AnswerReviewItemError,
    InvalidReviewAnswer,
    ProductNotFound,
    ReviewItemClosed,
    ReviewItemNotFound,
    ReviewItemOutdated,
)
from cava.core.identification.application.commands.identify_product import ListingIdentification
from cava.core.identification.application.handlers.listing_judge import ListingJudge, identifiers_of
from cava.core.identification.application.ports.collected_listings import CollectedListing, CollectedListings
from cava.core.identification.application.ports.product_repository import ProductRepository
from cava.core.identification.application.ports.review_item_repository import (
    ReviewItemAlreadyClosedError,
    ReviewItemRepository,
)
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import BrandedMpn, Gtin, ProductIdentifiers
from cava.core.identification.domain.review_item import (
    AnswerKind,
    JudgedCodes,
    ReviewAnswer,
    ReviewItem,
    ReviewItemId,
)
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result


class AnswerReviewItemHandler:
    def __init__(
        self,
        review_items: ReviewItemRepository,
        products: ProductRepository,
        listings: CollectedListings,
        judge: ListingJudge,
        clock: Clock,
    ) -> None:
        self._review_items = review_items
        self._products = products
        self._listings = listings
        self._judge = judge
        self._clock = clock

    def handle(self, request: AnswerReviewItem) -> Result[ListingIdentification, AnswerReviewItemError]:
        item = self._review_items.get(ReviewItemId(request.item_id))
        if item is None:
            return Err(ReviewItemNotFound(request.item_id))
        if not item.is_open:
            return Err(ReviewItemClosed(request.item_id))
        invalid = self._refusal_of(request)
        if invalid is not None:
            return Err(invalid)
        listing = self._listings.get(item.listing_id)
        if listing is None:
            raise ValueError(f"listing {item.listing_id} of review item {request.item_id} does not exist")
        if JudgedCodes.from_texts(listing.gtin, listing.mpn).changed_from(item.codes):
            return Err(ReviewItemOutdated(request.item_id))
        try:
            self._store_answer(request, item, listing)
        except ReviewItemAlreadyClosedError:
            return Err(ReviewItemClosed(request.item_id))
        # Read again: a run may have removed the link since, and the judge compares with the link it is given.
        [identification] = self._judge.judge((self._listings.get(item.listing_id) or listing,))
        return Ok(identification)

    def _refusal_of(self, request: AnswerReviewItem) -> InvalidReviewAnswer | ProductNotFound | None:
        if request.answer != "same":
            has_product = request.product_id is not None
            return InvalidReviewAnswer(f'the answer "{request.answer}" takes no product') if has_product else None
        if request.product_id is None:
            return InvalidReviewAnswer('the answer "same" needs a product')
        known = self._products.get(ProductId(request.product_id)) is not None
        return None if known else ProductNotFound(request.product_id)

    def _store_answer(self, request: AnswerReviewItem, item: ReviewItem, listing: CollectedListing) -> None:
        kind = AnswerKind(request.answer)
        if kind is AnswerKind.NEW:
            self._store_new_product(item, listing)
            return
        product_id = None if request.product_id is None else ProductId(request.product_id)
        self._review_items.save_answer(item.answered(ReviewAnswer(kind, product_id), self._clock.now()))

    def _store_new_product(self, item: ReviewItem, listing: CollectedListing) -> None:
        product = Product(ProductId.new(), listing.title, identifiers_of(listing))
        answered = item.answered(ReviewAnswer(AnswerKind.NEW, product.product_id), self._clock.now())
        # A code belongs to one product (BR-IDN-3), so the new one goes without each code that has an owner.
        while isinstance(saved := self._review_items.save_answer(answered, product), Err):
            product = dataclasses.replace(product, identifiers=_without(saved.error.code, product.identifiers))


def _without(code: Gtin | BrandedMpn, identifiers: ProductIdentifiers) -> ProductIdentifiers:
    match code:
        case Gtin():
            return dataclasses.replace(identifiers, gtins=identifiers.gtins - {code})
        case BrandedMpn():
            return dataclasses.replace(identifiers, mpn=None)
