from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class SavedList:
    shopping_list_id: UUID
    name: str
    product_ids: tuple[UUID, ...]


class OpenPurchaseLists(Protocol):
    """The seam of the purchase lists (#33): the products still to be bought."""

    def product_ids(self) -> tuple[UUID, ...]: ...


class SavedLists(Protocol):
    def saved_lists(self) -> tuple[SavedList, ...]:
        """Oldest first."""
        ...


class MonitoredScope(Protocol):
    """What a run collects for (BR-MON-3)."""

    def watched_product_ids(self) -> tuple[UUID, ...]: ...

    def saved_lists(self) -> tuple[SavedList, ...]:
        """Oldest first."""
        ...

    def open_purchase_list_product_ids(self) -> tuple[UUID, ...]: ...
