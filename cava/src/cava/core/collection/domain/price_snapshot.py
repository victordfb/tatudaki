import itertools
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from cava.core.collection.domain.collection_run import CollectionRunId
from cava.core.collection.domain.listing import ListingId
from cava.core.collection.domain.observation import ObservedListing, require_valid_price_and_stock
from cava.core.shared_kernel.clock import in_business_time_zone
from cava.core.shared_kernel.money import Money

OUTLIER_FACTOR = 10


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
    def of(
        cls,
        observation: ObservedListing,
        listing_id: ListingId,
        run_id: CollectionRunId,
        last_valid: PriceSnapshot | None = None,
    ) -> PriceSnapshot:
        """Suspect when a price is far off `last_valid`, the listing's newest priced snapshot that is not suspect."""
        return cls(
            listing_id=listing_id,
            run_id=run_id,
            card_price=observation.card_price,
            pix_price=observation.pix_price,
            stock=observation.stock,
            seen_at=observation.seen_at,
            suspect=last_valid is not None and _has_outlier(observation, last_valid),
        )


def _has_outlier(observation: ObservedListing, last_valid: PriceSnapshot) -> bool:
    new_prices = (observation.card_price, observation.pix_price)
    valid_prices = (last_valid.card_price, last_valid.pix_price)
    comparable = _both_known(zip(new_prices, valid_prices, strict=True))
    if not comparable:  # no kind of price in common
        comparable = _both_known(itertools.product(new_prices, valid_prices))
    return any(_is_outlier(new, valid) for new, valid in comparable)


def _both_known(pairs: Iterable[tuple[Money | None, Money | None]]) -> tuple[tuple[Money, Money], ...]:
    return tuple((new, valid) for new, valid in pairs if new is not None and valid is not None)


def _is_outlier(new: Money, valid: Money) -> bool:
    return new >= valid * OUTLIER_FACTOR or valid >= new * OUTLIER_FACTOR
