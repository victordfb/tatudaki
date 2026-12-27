from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from cava.core.identification.domain.match_decision import MatchDecision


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
