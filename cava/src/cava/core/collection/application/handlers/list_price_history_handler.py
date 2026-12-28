from typing import Never

from cava.core.collection.application.ports.listing_repository import ListingRepository
from cava.core.collection.application.queries.list_price_history import ListPriceHistory, PricePointView
from cava.core.shared_kernel.result import Ok, Result


class ListPriceHistoryHandler:
    def __init__(self, listings: ListingRepository) -> None:
        self._listings = listings

    def handle(self, request: ListPriceHistory) -> Result[tuple[PricePointView, ...], Never]:
        if not request.product_ids:
            return Ok(())
        points = self._listings.price_points_linked_to(request.product_ids, request.since, request.before)
        return Ok(tuple(PricePointView(p.product_id, p.source_id.value, p.seen_at, p.price) for p in points))
