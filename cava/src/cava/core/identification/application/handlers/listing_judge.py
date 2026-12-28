from collections.abc import Iterable
from uuid import UUID

from cava.core.identification.application.commands.identify_product import ListingIdentification
from cava.core.identification.application.ports.collected_listings import CollectedListing, CollectedListings
from cava.core.identification.application.ports.match_decision_repository import MatchDecisionRepository
from cava.core.identification.application.ports.product_matcher import ProductMatcher
from cava.core.identification.application.ports.product_repository import ProductRepository
from cava.core.identification.application.ports.product_text_matcher import ProductTextComparison, ProductTextMatcher
from cava.core.identification.application.ports.review_item_repository import (
    ReviewItemAlreadyClosedError,
    ReviewItemRepository,
)
from cava.core.identification.domain.listing_verdict import (
    Candidates,
    ListingEvidence,
    products_named_by,
    reach_verdict,
)
from cava.core.identification.domain.match_decision import (
    Conflict,
    Doubtful,
    Ignored,
    Linked,
    MatchDecision,
    Unmatched,
)
from cava.core.identification.domain.product import ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.identification.domain.product_text import TitleMark, marks_of
from cava.core.identification.domain.review_item import JudgedCodes, ReviewItem
from cava.core.shared_kernel.clock import Clock


class ListingJudge:
    """Decides what each listing is, and stores only what changed.

    There is no unit of work yet, so the review item, the decision and the link are each checked apart:
    whatever an interrupted run left behind is repaired by the next one. A listing whose question is
    answered while it is being judged is judged again, so that the answer counts.
    """

    def __init__(
        self,
        listings: CollectedListings,
        products: ProductRepository,
        code_matcher: ProductMatcher,
        text_matcher: ProductTextMatcher,
        decisions: MatchDecisionRepository,
        review_items: ReviewItemRepository,
        clock: Clock,
    ) -> None:
        self._listings = listings
        self._products = products
        self._code_matcher = code_matcher
        self._text_matcher = text_matcher
        self._decisions = decisions
        self._review_items = review_items
        self._clock = clock

    def judge(self, listings: Iterable[CollectedListing]) -> tuple[ListingIdentification, ...]:
        texts = self._text_matcher.with_known_products()
        return tuple(self._judge_until_settled(listing, texts) for listing in listings)

    def _judge_until_settled(self, listing: CollectedListing, texts: ProductTextComparison) -> ListingIdentification:
        while (identification := self._judge_one(listing, texts)) is None:
            listing = self._listings.get(listing.listing_id) or listing  # the answer also changed its link
        return identification

    def _judge_one(self, listing: CollectedListing, texts: ProductTextComparison) -> ListingIdentification | None:
        """None when the question was closed or answered meanwhile, so the verdict may ignore an answer."""
        codes = JudgedCodes.from_texts(listing.gtin, listing.mpn)
        # Read before the answers, so that a question closed in between refuses the save instead of opening another.
        current = self._review_items.open_item_of(listing.listing_id)
        remembered = self._review_items.latest_answered_of(listing.listing_id)
        verdict = reach_verdict(self._evidence_for(listing, codes, remembered, texts), remembered)
        try:
            self._keep_question(current, listing.listing_id, codes, verdict.question)
        except ReviewItemAlreadyClosedError:
            return None
        self._keep_decision(listing.listing_id, verdict.decision)
        self._keep_link(listing, verdict.decision)
        # Not every answer refuses a save: the question may be unchanged, or answered after it was saved.
        if self._review_items.latest_answered_of(listing.listing_id) != remembered:
            return None
        return _identification_of(listing.listing_id, verdict.decision)

    def _evidence_for(
        self,
        listing: CollectedListing,
        codes: JudgedCodes,
        remembered: ReviewItem | None,
        texts: ProductTextComparison,
    ) -> ListingEvidence:
        by_codes = self._code_matcher.match(identifiers_of(listing))
        rejected = frozenset[ProductId]() if remembered is None else remembered.rejected_for(codes)
        return ListingEvidence(
            codes=codes,
            marks=marks_of(listing.title),
            by_codes=by_codes,
            by_text=texts.match(listing, rejected),
            bundles=frozenset(filter(self._is_a_bundle, products_named_by(by_codes))),
        )

    def _is_a_bundle(self, product_id: ProductId) -> bool:
        product = self._products.get(product_id)
        return product is not None and TitleMark.BUNDLE in marks_of(product.name)

    def _keep_question(
        self, current: ReviewItem | None, listing_id: UUID, codes: JudgedCodes, question: Candidates | None
    ) -> None:
        if current is None:
            if question is not None:
                self._review_items.save(ReviewItem.opened(listing_id, codes, question, self._clock.now()))
        elif question is None:
            self._review_items.save(current.withdrawn(self._clock.now()))
        else:
            updated = current.updated(codes.or_else(current.codes), question)
            if updated != current:
                self._review_items.save(updated)

    def _keep_decision(self, listing_id: UUID, decision: MatchDecision) -> None:
        stored = self._decisions.get(listing_id)
        if stored is None or stored.decision != decision:
            self._decisions.save(listing_id, decision, self._clock.now())

    def _keep_link(self, listing: CollectedListing, decision: MatchDecision) -> None:
        product_id = decision.product_id if isinstance(decision, Linked) else None
        if listing.product_id != product_id:
            self._listings.link(listing.listing_id, product_id)


def identifiers_of(listing: CollectedListing) -> ProductIdentifiers:
    return ProductIdentifiers.from_texts(
        gtins=() if listing.gtin is None else (listing.gtin,),
        brand=listing.brand,
        model=listing.model,
        mpn=listing.mpn,
    )


def _identification_of(listing_id: UUID, decision: MatchDecision) -> ListingIdentification:
    match decision:
        case Linked(product_id, basis):
            return ListingIdentification(listing_id, "linked", product_id=product_id.value, basis=basis.value)
        case Conflict(gtin_product, mpn_product):
            return ListingIdentification(
                listing_id, "conflict", gtin_product_id=gtin_product.value, mpn_product_id=mpn_product.value
            )
        case Unmatched():
            return ListingIdentification(listing_id, "unmatched")
        case Doubtful():
            return ListingIdentification(listing_id, "doubtful")
        case Ignored():
            return ListingIdentification(listing_id, "ignored")
