import logging
from typing import Never, assert_never
from uuid import UUID

from cava.core.monitoring.application.ports.monitored_scope import SavedList
from cava.core.planning.application.queries.list_saved_shopping_lists import (
    ListSavedShoppingLists,
    SavedShoppingListView,
)
from cava.core.shared_kernel.messaging import RequestHandler
from cava.core.shared_kernel.result import Err, Ok

_logger = logging.getLogger(__name__)


class PlanningSavedLists:
    """Translates between monitoring and the planning context, which decides what a saved list is (D2)."""

    def __init__(
        self,
        list_saved_shopping_lists: RequestHandler[ListSavedShoppingLists, tuple[SavedShoppingListView, ...], Never],
    ) -> None:
        self._list_saved_shopping_lists = list_saved_shopping_lists

    def saved_lists(self) -> tuple[SavedList, ...]:
        match self._list_saved_shopping_lists.handle(ListSavedShoppingLists()):
            case Ok(views):
                return tuple(_saved_list_from(view) for view in reversed(views))  # oldest first
            case Err(impossible):
                assert_never(impossible)


def _saved_list_from(view: SavedShoppingListView) -> SavedList:
    product_ids: list[UUID] = []
    for product_id in view.product_ids:
        try:
            product_ids.append(UUID(product_id))
        except ValueError:
            _logger.warning(
                "The saved list %s has the product id %s, which is not a Cava product", view.name, product_id
            )
    return SavedList(view.shopping_list_id, view.name, tuple(product_ids))
