from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Never
from uuid import UUID

from cava.core.shared_kernel.messaging import Query

# Entry modules may import this module, so it carries primitives only, never identification-domain types.


@dataclass(frozen=True, slots=True)
class ReviewCandidateView:
    product_id: UUID
    name: str
    reason: Literal["EAN", "MPN", "TEXT", "ANSWER"]  # "ANSWER": an earlier answer, given for other codes
    similarity: int | None  # percent; only by "TEXT"


@dataclass(frozen=True, slots=True)
class ReviewItemView:
    item_id: UUID
    opened_at: datetime  # aware, America/Sao_Paulo
    listing_id: UUID
    source: str  # the source's id, as in `SourceHealthView.source`
    title: str
    url: str
    gtin: str | None  # this and the next three: as the page shows them
    brand: str | None
    model: str | None
    mpn: str | None
    candidates: tuple[ReviewCandidateView, ...]  # empty when no product is close


@dataclass(frozen=True, slots=True)
class ListReviewItems(Query[tuple[ReviewItemView, ...], Never]):
    """The open review items, oldest first; those of closed listings are left out until the listing reopens."""
