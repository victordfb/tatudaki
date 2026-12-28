from typing import Protocol
from uuid import UUID

from cava.core.shared_kernel.money import Money
from cava.core.watchlists.domain.watchlist_item import WatchlistItem


class WatchlistRepository(Protocol):
    def add(self, item: WatchlistItem) -> bool:
        """False: the product is already on the watchlist and nothing was stored."""
        ...

    def get(self, product_id: UUID) -> WatchlistItem | None: ...

    def set_target(self, product_id: UUID, target_price: Money | None) -> bool:
        """False: the product is not on the watchlist."""
        ...

    def remove(self, product_id: UUID) -> bool:
        """False: the product is not on the watchlist."""
        ...

    def list_all(self) -> tuple[WatchlistItem, ...]:
        """Oldest first: added_at, then product id."""
        ...
