from uuid import UUID

from cava.core.identification.application.commands.identify_product import (
    IdentifyProduct,
    ListingsIdentified,
    UnknownListings,
)
from cava.core.identification.application.handlers.listing_judge import ListingJudge
from cava.core.identification.application.ports.collected_listings import CollectedListing, CollectedListings
from cava.core.shared_kernel.result import Err, Ok, Result


class IdentifyProductHandler:
    def __init__(self, listings: CollectedListings, judge: ListingJudge) -> None:
        self._listings = listings
        self._judge = judge

    def handle(self, request: IdentifyProduct) -> Result[ListingsIdentified, UnknownListings]:
        return self._listings_to_judge(request.listing_ids).map(
            lambda listings: ListingsIdentified(self._judge.judge(listings))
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
