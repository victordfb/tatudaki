from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from cava.core.shared_kernel.messaging import Command

# Entry modules may import this module, so it carries primitives only, never identification-domain types.


@dataclass(frozen=True, slots=True)
class ListingIdentification:
    listing_id: UUID
    outcome: Literal["linked", "unmatched", "conflict", "doubtful", "ignored"]
    product_id: UUID | None = None  # this and the basis: only when linked
    basis: Literal["EAN", "MPN", "TEXT", "ANSWER"] | None = None
    gtin_product_id: UUID | None = None  # this and the next: only when in conflict
    mpn_product_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class ListingsIdentified:
    listings: tuple[ListingIdentification, ...]  # one per judged listing


@dataclass(frozen=True, slots=True)
class UnknownListings:
    listing_ids: tuple[UUID, ...]

    @property
    def message(self) -> str:
        return "unknown listings: " + ", ".join(str(listing_id) for listing_id in self.listing_ids)


@dataclass(frozen=True, slots=True)
class IdentifyProduct(Command[ListingsIdentified, UnknownListings]):
    """Links listings by code, text or an earlier answer, and opens a review item for each doubtful one."""

    listing_ids: tuple[UUID, ...] = ()  # empty: every open listing of every source
