from uuid import UUID

from cava.core.collection.application.ports.listing_repository import ListingRepository
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.identification.application.ports.collected_listings import CollectedListing
from cava.core.identification.domain.product import ProductId


class CollectedListingsAdapter:
    """The only identification module that knows the collection context."""

    def __init__(self, listings: ListingRepository) -> None:
        self._listings = listings

    def get(self, listing_id: UUID) -> CollectedListing | None:
        listing = self._listings.get(ListingId(listing_id))
        return None if listing is None else _collected_listing_from(listing)

    def open_listings(self) -> tuple[CollectedListing, ...]:
        return tuple(_collected_listing_from(listing) for listing in self._listings.open_listings())

    def link(self, listing_id: UUID, product_id: ProductId | None) -> None:
        listing = self._listings.get(ListingId(listing_id))
        if listing is None:
            raise ValueError(f"listing {listing_id} does not exist")
        self._listings.save(listing.linked_to(None if product_id is None else str(product_id.value)))


def _collected_listing_from(listing: Listing) -> CollectedListing:
    return CollectedListing(
        listing_id=listing.listing_id.value,
        gtin=listing.identifiers.gtin,
        brand=listing.identifiers.brand,
        model=listing.identifiers.model,
        mpn=listing.identifiers.mpn,
        product_id=None if listing.product_id is None else ProductId(UUID(listing.product_id)),
        title=listing.title,
        url=listing.url,
        source=listing.source_id.value,
    )
