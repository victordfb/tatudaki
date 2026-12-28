from collections.abc import Mapping, Set
from datetime import datetime
from typing import Protocol

from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import ListingKey
from cava.core.collection.domain.price_point import PricePoint
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import SourceId


class ListingRepository(Protocol):
    """Snapshots are append-only (BR-COL-2), so nothing here updates or deletes one."""

    def find(self, key: ListingKey) -> Listing | None: ...

    def get(self, listing_id: ListingId) -> Listing | None: ...

    def open_listings(self) -> tuple[Listing, ...]:
        """Of every source, oldest listing first."""
        ...

    def open_listings_of(self, source_id: SourceId) -> tuple[Listing, ...]:
        """Oldest listing first."""
        ...

    def open_listings_linked_to(self, product_ids: Set[str]) -> tuple[Listing, ...]:
        """Of every source, oldest listing first."""
        ...

    def record(self, listing: Listing, snapshot: PriceSnapshot) -> None:
        """Stores the listing, its seller's latest public data and the snapshot, all or nothing."""
        ...

    def save(self, listing: Listing) -> None:
        """Stores the listing alone; a seller already known keeps its data, which only `record` refreshes."""
        ...

    def snapshots_of(self, listing_id: ListingId) -> tuple[PriceSnapshot, ...]:
        """Oldest first."""
        ...

    def last_valid_snapshot_of(self, listing_id: ListingId) -> PriceSnapshot | None:
        """The newest one that has a price and is not suspect."""
        ...

    def newest_trusted_snapshots_of(self, listing_ids: Set[ListingId]) -> Mapping[ListingId, PriceSnapshot]:
        """Per listing, the newest one that is not suspect, with or without a price; a listing without one is absent."""
        ...

    def price_points_linked_to(
        self, product_ids: Set[str], since: datetime, before: datetime
    ) -> tuple[PricePoint, ...]:
        """The trusted prices of new listings linked to the products, open or closed, in stock or of unknown stock,
        seen from `since` (included) until `before` (excluded); oldest first."""
        ...
