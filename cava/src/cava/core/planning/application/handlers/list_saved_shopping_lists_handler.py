from typing import Never

from cava.core.planning.application.ports.shopping_list_repository import ShoppingListRepository
from cava.core.planning.application.queries.list_saved_shopping_lists import (
    ListSavedShoppingLists,
    SavedShoppingListView,
)
from cava.core.planning.domain.saved_lists import saved_lists_of
from cava.core.shared_kernel.result import Ok, Result


class ListSavedShoppingListsHandler:
    def __init__(self, shopping_lists: ShoppingListRepository) -> None:
        self._shopping_lists = shopping_lists

    def handle(self, request: ListSavedShoppingLists) -> Result[tuple[SavedShoppingListView, ...], Never]:
        return Ok(
            tuple(
                SavedShoppingListView(
                    shopping_list.shopping_list_id.value,
                    shopping_list.name,
                    tuple(sorted(product_id.value for product_id in shopping_list.product_ids())),
                )
                for shopping_list in saved_lists_of(self._shopping_lists.list_all())
            )
        )
