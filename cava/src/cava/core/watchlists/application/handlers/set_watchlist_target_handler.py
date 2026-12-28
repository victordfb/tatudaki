from cava.core.shared_kernel.result import Err, Ok, Result
from cava.core.watchlists.application.commands.add_watchlist_item import InvalidTarget
from cava.core.watchlists.application.commands.remove_watchlist_item import NotOnWatchlist
from cava.core.watchlists.application.commands.set_watchlist_target import (
    SetWatchlistTarget,
    SetWatchlistTargetError,
    WatchlistTargetSet,
)
from cava.core.watchlists.application.ports.watchlist_repository import WatchlistRepository
from cava.core.watchlists.domain.watchlist_item import is_valid_target


class SetWatchlistTargetHandler:
    def __init__(self, items: WatchlistRepository) -> None:
        self._items = items

    def handle(self, request: SetWatchlistTarget) -> Result[WatchlistTargetSet, SetWatchlistTargetError]:
        if request.target_price is not None and not is_valid_target(request.target_price):
            return Err(InvalidTarget(request.target_price))
        if not self._items.set_target(request.product_id, request.target_price):
            return Err(NotOnWatchlist(request.product_id))
        return Ok(WatchlistTargetSet(request.product_id, request.target_price))
