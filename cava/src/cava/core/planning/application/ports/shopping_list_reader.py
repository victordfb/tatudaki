from typing import Protocol

from cava.core.planning.application.queries.read_shopping_list import ShoppingListRead, UnreadableShoppingList
from cava.core.shared_kernel.result import Result


class ShoppingListReader(Protocol):
    def read(self, content: str | bytes) -> Result[ShoppingListRead, UnreadableShoppingList]:
        """All the lines, or every problem when there is at least one."""
        ...
