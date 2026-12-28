from dataclasses import dataclass
from uuid import UUID

from cava.core.shared_kernel.messaging import Command


@dataclass(frozen=True, slots=True)
class NotOnWatchlist:
    product_id: UUID

    @property
    def message(self) -> str:
        return f"the product {self.product_id} is not on the watchlist"


@dataclass(frozen=True, slots=True)
class WatchlistItemRemoved:
    product_id: UUID
    cleared_alerts: int


@dataclass(frozen=True, slots=True)
class RemoveWatchlistItem(Command[WatchlistItemRemoved, NotOnWatchlist]):
    """Stops the alerts of the item and clears its open ones; the product stays collected."""

    product_id: UUID
