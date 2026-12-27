from dataclasses import dataclass, field
from datetime import datetime

from cava.core.collection.domain.listing_details import (
    Condition,
    ListingIdentifiers,
    ListingKey,
    Seller,
    require_valid_listing_details,
)
from cava.core.collection.domain.source import SourceId
from cava.core.shared_kernel.clock import in_business_time_zone
from cava.core.shared_kernel.money import Money


@dataclass(frozen=True, slots=True)
class ObservedListing:
    """What a connector read from a page about one listing."""

    source_id: SourceId
    external_id: str
    seller: Seller
    url: str
    title: str
    condition: Condition
    card_price: Money | None  # single payment (1x)
    pix_price: Money | None
    stock: int | None  # 0: out of stock; None: available, with no quantity shown
    seen_at: datetime
    per_customer_limit: int | None = None
    identifiers: ListingIdentifiers = field(default_factory=ListingIdentifiers)

    def __post_init__(self) -> None:
        require_valid_listing_details(self.external_id, self.url, self.title, self.per_customer_limit)
        require_valid_price_and_stock(self.card_price, self.pix_price, self.stock)
        object.__setattr__(self, "seen_at", in_business_time_zone(self.seen_at))

    @property
    def key(self) -> ListingKey:
        return ListingKey(self.source_id, self.seller.external_id, self.external_id)


@dataclass(frozen=True, slots=True)
class ListingGone:
    """The source says the page no longer exists (BR-COL-9)."""


def require_valid_price_and_stock(card_price: Money | None, pix_price: Money | None, stock: int | None) -> None:
    for price in (card_price, pix_price):
        if price is not None and not price.is_positive():
            raise ValueError(f"a listing price must be positive, got {price}")
    if stock is not None and stock < 0:
        raise ValueError(f"a listing cannot have a negative stock, got {stock}")
    if stock != 0 and card_price is None and pix_price is None:
        raise ValueError("only an out-of-stock listing may have no price")
