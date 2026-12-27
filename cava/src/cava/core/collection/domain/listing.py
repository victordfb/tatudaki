import dataclasses
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from cava.core.collection.domain.listing_details import (
    Condition,
    ListingIdentifiers,
    ListingKey,
    Seller,
    require_valid_listing_details,
)
from cava.core.collection.domain.observation import ObservedListing
from cava.core.collection.domain.source import SourceId
from cava.core.shared_kernel.clock import in_business_time_zone


@dataclass(frozen=True, slots=True)
class ListingId:
    value: uuid.UUID

    @classmethod
    def new(cls) -> ListingId:
        return cls(uuid.uuid7())


@dataclass(frozen=True, slots=True)
class Listing:
    """A product's page at one seller, with the details last seen; its prices live in the snapshots."""

    listing_id: ListingId
    source_id: SourceId
    external_id: str
    seller: Seller
    url: str
    title: str
    condition: Condition
    per_customer_limit: int | None = None
    identifiers: ListingIdentifiers = field(default_factory=ListingIdentifiers)
    product_id: str | None = None  # None: not matched to a product yet
    closed_at: datetime | None = None  # None: open

    def __post_init__(self) -> None:
        require_valid_listing_details(self.external_id, self.url, self.title, self.per_customer_limit)
        if self.closed_at is not None:
            object.__setattr__(self, "closed_at", in_business_time_zone(self.closed_at))

    @classmethod
    def first_seen(cls, observation: ObservedListing) -> Listing:
        return cls(
            listing_id=ListingId.new(),
            source_id=observation.source_id,
            external_id=observation.external_id,
            seller=observation.seller,
            url=observation.url,
            title=observation.title,
            condition=observation.condition,
            per_customer_limit=observation.per_customer_limit,
            identifiers=observation.identifiers,
        )

    @property
    def key(self) -> ListingKey:
        return ListingKey(self.source_id, self.seller.external_id, self.external_id)

    @property
    def is_open(self) -> bool:
        return self.closed_at is None

    def updated_from(self, observation: ObservedListing) -> Listing:
        """Takes the latest details and reopens the listing: a page that was just seen is not gone."""
        if observation.key != self.key:
            raise ValueError(f"listing {self.key} cannot be updated from an observation of {observation.key}")
        return dataclasses.replace(
            self,
            seller=observation.seller,
            url=observation.url,
            title=observation.title,
            condition=observation.condition,
            per_customer_limit=observation.per_customer_limit,
            identifiers=observation.identifiers.or_else(self.identifiers),
            closed_at=None,
        )

    def linked_to(self, product_id: str | None) -> Listing:
        return dataclasses.replace(self, product_id=product_id)

    def closed(self, at: datetime) -> Listing:
        return dataclasses.replace(self, closed_at=at)
