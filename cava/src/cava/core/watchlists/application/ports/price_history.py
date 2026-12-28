from collections.abc import Mapping
from datetime import datetime
from typing import Protocol
from uuid import UUID

from cava.core.watchlists.domain.price_rules import HistoryPoint


class PriceHistory(Protocol):
    def points(
        self, product_ids: frozenset[UUID], since: datetime, before: datetime
    ) -> Mapping[UUID, tuple[HistoryPoint, ...]]:
        """Per product its trusted prices from `since` (included) until `before` (excluded), oldest first."""
        ...
