from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from cava.core.identification.domain.product import ProductId


@dataclass(frozen=True, slots=True)
class CollectedListing:
    """What identification may know of a listing. The condition is left out: it never affects identity (BR-IDN-10)."""

    listing_id: UUID
    gtin: str | None = None  # the codes are as the page shows them, not validated
    brand: str | None = None
    model: str | None = None
    mpn: str | None = None
    product_id: ProductId | None = None  # None: not linked
    title: str = ""
    url: str = ""
    source: str = ""  # the source's id


class CollectedListings(Protocol):
    def get(self, listing_id: UUID) -> CollectedListing | None:
        """Open or closed."""
        ...

    def open_listings(self) -> tuple[CollectedListing, ...]:
        """Of every source, oldest first."""
        ...

    def link(self, listing_id: UUID, product_id: ProductId | None) -> None:
        """Changes only the listing's product; None unlinks it."""
        ...
