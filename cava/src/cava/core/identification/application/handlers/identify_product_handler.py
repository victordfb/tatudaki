from uuid import UUID

from cava.core.identification.application.commands.identify_product import (
    IdentifyProduct,
    ListingIdentification,
    ListingsIdentified,
    UnknownListings,
)
from cava.core.identification.application.ports.collected_listings import CollectedListing, CollectedListings
from cava.core.identification.application.ports.match_decision_repository import MatchDecisionRepository
from cava.core.identification.application.ports.product_matcher import ProductMatcher
from cava.core.identification.domain.match_decision import Conflict, Linked, MatchDecision, Unmatched
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result


class IdentifyProductHandler:
    def __init__(
        self, listings: CollectedListings, matcher: ProductMatcher, decisions: MatchDecisionRepository, clock: Clock
    ) -> None:
        self._listings = listings
        self._matcher = matcher
        self._decisions = decisions
        self._clock = clock

    def handle(self, request: IdentifyProduct) -> Result[ListingsIdentified, UnknownListings]:
        return self._listings_to_judge(request.listing_ids).map(
            lambda listings: ListingsIdentified(tuple(self._identify(listing) for listing in listings))
        )

    def _listings_to_judge(
        self, listing_ids: tuple[UUID, ...]
    ) -> Result[tuple[CollectedListing, ...], UnknownListings]:
        if not listing_ids:
            return Ok(self._listings.open_listings())
        found = {listing_id: self._listings.get(listing_id) for listing_id in listing_ids}
        unknown = tuple(listing_id for listing_id, listing in found.items() if listing is None)
        if unknown:
            return Err(UnknownListings(unknown))
        return Ok(tuple(listing for listing in found.values() if listing is not None))

    def _identify(self, listing: CollectedListing) -> ListingIdentification:
        decision = self._matcher.match(_identifiers_of(listing))
        stored = self._decisions.get(listing.listing_id)
        if stored is None or stored.decision != decision:
            self._decisions.save(listing.listing_id, decision, self._clock.now())
        # Checked apart from the decision: there is no unit of work yet, so an earlier run may have stored only that.
        product_id = decision.product_id if isinstance(decision, Linked) else None
        if listing.product_id != product_id:
            self._listings.link(listing.listing_id, product_id)
        return _identification_of(listing.listing_id, decision)


def _identifiers_of(listing: CollectedListing) -> ProductIdentifiers:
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
