import logging
from typing import Never, assert_never
from uuid import UUID

from cava.core.monitoring.application.ports.monitored_scope import SavedList, SavedLists
from cava.core.purchasing.application.queries.list_purchase_lists import ListPurchaseLists, PurchaseListView
from cava.core.shared_kernel.messaging import RequestHandler
from cava.core.shared_kernel.result import Err, Ok

_logger = logging.getLogger(__name__)

type _ListPurchaseLists = RequestHandler[ListPurchaseLists, tuple[PurchaseListView, ...], Never]


class PurchasingOpenPurchaseLists:
    """Translates between monitoring and the Purchasing context: the products of the lists still to buy, frozen or
    not, are collected so a re-plan of what remains has fresh offers (BR-MON-3, Q51 D14). A dismissed list is not."""

    def __init__(self, list_purchase_lists: _ListPurchaseLists) -> None:
        self._list_purchase_lists = list_purchase_lists

    def product_ids(self) -> tuple[UUID, ...]:
        product_ids: list[UUID] = []
        for view in _views_of(self._list_purchase_lists, include_dismissed=False):
            for product_id in view.product_ids:
                try:
                    product_ids.append(UUID(product_id))
                except ValueError:
                    _logger.warning(
                        "The purchase list %s has the product id %s, not a Cava product", view.name, product_id
                    )
        return tuple(product_ids)


class ReplannableSavedLists:
    """The saved lists that a run re-plans as a whole: not a list that is frozen by a recorded purchase, and not a
    dismissed one (BR-BP-33, BR-BP-35)."""

    def __init__(self, saved_lists: SavedLists, list_purchase_lists: _ListPurchaseLists) -> None:
        self._saved_lists = saved_lists
        self._list_purchase_lists = list_purchase_lists

    def saved_lists(self) -> tuple[SavedList, ...]:
        kept_back = {
            view.shopping_list_id
            for view in _views_of(self._list_purchase_lists, include_dismissed=True)
            if not view.automatically_replannable
        }
        return tuple(saved for saved in self._saved_lists.saved_lists() if saved.shopping_list_id not in kept_back)


def _views_of(handler: _ListPurchaseLists, *, include_dismissed: bool) -> tuple[PurchaseListView, ...]:
    match handler.handle(ListPurchaseLists(include_dismissed=include_dismissed)):
        case Ok(views):
            return views
        case Err(impossible):
            assert_never(impossible)
