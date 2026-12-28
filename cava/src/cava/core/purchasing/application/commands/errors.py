from dataclasses import dataclass
from uuid import UUID

# Entry modules may import these modules, so they carry primitives and Money only, never purchasing-domain types.


@dataclass(frozen=True, slots=True)
class InvalidPurchaseRequest:
    reason: str

    @property
    def message(self) -> str:
        return self.reason


@dataclass(frozen=True, slots=True)
class ListNotFound:
    shopping_list_id: UUID

    @property
    def message(self) -> str:
        return f"unknown shopping list: {self.shopping_list_id}"


@dataclass(frozen=True, slots=True)
class ListDismissed:
    """A dismissed list is never marked or recorded again (Q51 D11)."""

    shopping_list_id: UUID

    @property
    def message(self) -> str:
        return f"shopping list {self.shopping_list_id} was dismissed"
