from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from cava.core.shared_kernel.messaging import Command
from cava.core.shared_kernel.money import Money

# Entry modules may import this module, so it carries primitives and Money only.


@dataclass(frozen=True, slots=True)
class WatchlistItemAdded:
    product_id: UUID
    product_created: bool  # False: Cava already knew the product
    outcome: Literal["item_added"] = "item_added"


@dataclass(frozen=True, slots=True)
class ItemNotResolvable:
    rejection: Literal["identifier_conflict", "no_usable_identifier", "ambiguous_model"]
    detail: str | None

    @property
    def message(self) -> str:
        return self.detail or f"the item cannot be identified: {self.rejection}"


@dataclass(frozen=True, slots=True)
class AlreadyOnWatchlist:
    product_id: UUID

    @property
    def message(self) -> str:
        return f"the product {self.product_id} is already on the watchlist"


@dataclass(frozen=True, slots=True)
class InvalidTarget:
    target_price: Money

    @property
    def message(self) -> str:
        return f"the target price must be positive, got {self.target_price}"


type AddWatchlistItemError = ItemNotResolvable | AlreadyOnWatchlist | InvalidTarget


@dataclass(frozen=True, slots=True)
class AddWatchlistItem(Command[WatchlistItemAdded, AddWatchlistItemError]):
    """Watches the product these identifiers name, creating it when unknown; the target is optional."""

    ean: str | None = None
    mpn: str | None = None
    brand: str | None = None
    model: str | None = None
    target_price: Money | None = None
