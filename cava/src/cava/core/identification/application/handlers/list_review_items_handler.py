from collections.abc import Mapping
from typing import Never

from cava.core.identification.application.ports.collected_listings import CollectedListing, CollectedListings
from cava.core.identification.application.ports.product_repository import ProductRepository
from cava.core.identification.application.ports.review_item_repository import ReviewItemRepository
from cava.core.identification.application.queries.list_review_items import (
    ListReviewItems,
    ReviewCandidateView,
    ReviewItemView,
)
from cava.core.identification.domain.product import ProductId
from cava.core.identification.domain.review_item import ReviewItem
from cava.core.shared_kernel.result import Ok, Result


class ListReviewItemsHandler:
    def __init__(
        self, review_items: ReviewItemRepository, listings: CollectedListings, products: ProductRepository
    ) -> None:
        self._review_items = review_items
        self._listings = listings
        self._products = products

    def handle(self, request: ListReviewItems) -> Result[tuple[ReviewItemView, ...], Never]:
        # Before the products, which are never deleted: each candidate then has its name.
        items = self._review_items.open_items()
        open_listings = {listing.listing_id: listing for listing in self._listings.open_listings()}
        names = {product.product_id: product.name for product in self._products.all()}
        return Ok(
            tuple(
                _view_of(item, open_listings[item.listing_id], names)
                for item in items
                if item.listing_id in open_listings
            )
        )


def _view_of(item: ReviewItem, listing: CollectedListing, names: Mapping[ProductId, str]) -> ReviewItemView:
    return ReviewItemView(
        item_id=item.item_id.value,
        opened_at=item.opened_at,
        listing_id=listing.listing_id,
        source=listing.source,
        title=listing.title,
        url=listing.url,
        gtin=listing.gtin,
        brand=listing.brand,
        model=listing.model,
        mpn=listing.mpn,
        candidates=tuple(
            ReviewCandidateView(
                candidate.product_id.value, names[candidate.product_id], candidate.reason.value, candidate.similarity
            )
            for candidate in item.candidates
        ),
    )
