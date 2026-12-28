from typing import Protocol

from cava.core.planning.domain.shopping_list import ShoppingList, ShoppingListId


class ShoppingListRepository(Protocol):
    def add(self, shopping_list: ShoppingList) -> None: ...

    def get(self, shopping_list_id: ShoppingListId) -> ShoppingList | None: ...

    def list_all(self) -> tuple[ShoppingList, ...]:
        """Newest first: created_at descending, then id descending."""
        ...
