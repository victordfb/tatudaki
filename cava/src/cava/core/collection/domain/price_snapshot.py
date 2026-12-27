from dataclasses import dataclass
from datetime import datetime

from cava.core.collection.domain.collection_run import CollectionRunId
from cava.core.collection.domain.listing import ListingId
from cava.core.collection.domain.observation import ObservedListing, require_valid_price_and_stock
from cava.core.shared_kernel.clock import in_business_time_zone
from cava.core.shared_kernel.money import Money


@dataclass(frozen=True, slots=True)
class PriceSnapshot:
    """One observation of a listing's price and stock; it never changes (BR-COL-2)."""

    listing_id: ListingId
    run_id: CollectionRunId
    card_price: Money | None  # single payment (1x)
    pix_price: Money | None
    stock: int | None  # 0: out of stock; None: available, with no quantity shown
    seen_at: datetime
    suspect: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "seen_at", in_business_time_zone(self.seen_at))
        require_valid_price_and_stock(self.card_price, self.pix_price, self.stock)

    @classmethod
    def of(cls, observation: ObservedListing, listing_id: ListingId, run_id: CollectionRunId) -> PriceSnapshot:
        return cls(
            listing_id=listing_id,
            run_id=run_id,
            card_price=observation.card_price,
            pix_price=observation.pix_price,
            stock=observation.stock,
            seen_at=observation.seen_at,
        )
