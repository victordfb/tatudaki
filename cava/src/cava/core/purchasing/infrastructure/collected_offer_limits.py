import uuid
from collections.abc import Collection

from cava.core.collection.application.ports.listing_repository import ListingRepository
from cava.core.collection.domain.listing import ListingId


class CollectedOfferLimits:
    """The per-customer limit that a collected listing shows; an offer id is the id of its listing (Q51 D12)."""

    def __init__(self, listings: ListingRepository) -> None:
        self._listings = listings

    def per_customer_limits(self, offer_ids: Collection[str]) -> dict[str, int]:
        limits: dict[str, int] = {}
        for offer_id in offer_ids:
            try:
                listing_id = ListingId(uuid.UUID(offer_id))
            except ValueError:
                continue  # a hand-made fixture offer is not a listing
            listing = self._listings.get(listing_id)
            if listing is not None and listing.per_customer_limit is not None:
                limits[offer_id] = listing.per_customer_limit
        return limits
