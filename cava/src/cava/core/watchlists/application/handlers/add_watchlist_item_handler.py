from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result
from cava.core.watchlists.application.commands.add_watchlist_item import (
    AddWatchlistItem,
    AddWatchlistItemError,
    AlreadyOnWatchlist,
    InvalidTarget,
    ItemNotResolvable,
    WatchlistItemAdded,
)
from cava.core.watchlists.application.ports.product_resolver import ProductResolver, UnresolvableProduct
from cava.core.watchlists.application.ports.watchlist_repository import WatchlistRepository
from cava.core.watchlists.domain.watchlist_item import WatchlistItem, is_valid_target


class AddWatchlistItemHandler:
    def __init__(self, items: WatchlistRepository, resolver: ProductResolver, clock: Clock) -> None:
        self._items = items
        self._resolver = resolver
        self._clock = clock

    def handle(self, request: AddWatchlistItem) -> Result[WatchlistItemAdded, AddWatchlistItemError]:
        if request.target_price is not None and not is_valid_target(request.target_price):
            return Err(InvalidTarget(request.target_price))
        resolved = self._resolver.resolve(request.ean, request.mpn, request.brand, request.model)
        if isinstance(resolved, UnresolvableProduct):
            return Err(ItemNotResolvable(resolved.rejection, resolved.detail))
        if not self._items.add(WatchlistItem(resolved.product_id, request.target_price, self._clock.now())):
            return Err(AlreadyOnWatchlist(resolved.product_id))
        return Ok(WatchlistItemAdded(resolved.product_id, resolved.created))
