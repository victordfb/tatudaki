from dataclasses import dataclass
from uuid import UUID

from cava.core.shared_kernel.messaging import Command
from cava.core.shared_kernel.money import Money
from cava.core.watchlists.application.commands.add_watchlist_item import InvalidTarget
from cava.core.watchlists.application.commands.remove_watchlist_item import NotOnWatchlist

type SetWatchlistTargetError = NotOnWatchlist | InvalidTarget


@dataclass(frozen=True, slots=True)
class WatchlistTargetSet:
    product_id: UUID
    target_price: Money | None


@dataclass(frozen=True, slots=True)
class SetWatchlistTarget(Command[WatchlistTargetSet, SetWatchlistTargetError]):
    """Changes the item's target price; None clears it."""

    product_id: UUID
    target_price: Money | None
