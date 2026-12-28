from collections.abc import Set
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from cava.core.identification.domain.match_decision import MatchDecision
from cava.core.identification.domain.product import ProductId


@dataclass(frozen=True, slots=True)
class StoredMatchDecision:
    decision: MatchDecision
    decided_at: datetime


class MatchDecisionRepository(Protocol):
    """The latest decision of each listing."""

    def get(self, listing_id: UUID) -> StoredMatchDecision | None: ...

    def save(self, listing_id: UUID, decision: MatchDecision, decided_at: datetime) -> None:
        """Replaces what was stored for the listing."""
        ...

    def listings_in_conflict_over(self, product_ids: Set[ProductId]) -> frozenset[UUID]:
        """The listings whose latest decision is a conflict that names any of the products."""
        ...
