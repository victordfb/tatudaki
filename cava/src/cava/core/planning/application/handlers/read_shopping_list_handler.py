from cava.core.planning.application.ports.shopping_list_reader import ShoppingListReader
from cava.core.planning.application.queries.read_shopping_list import (
    ReadShoppingList,
    ShoppingListRead,
    UnreadableShoppingList,
)
from cava.core.shared_kernel.result import Result


class ReadShoppingListHandler:
    def __init__(self, reader: ShoppingListReader) -> None:
        self._reader = reader

    def handle(self, request: ReadShoppingList) -> Result[ShoppingListRead, UnreadableShoppingList]:
        return self._reader.read(request.content)
