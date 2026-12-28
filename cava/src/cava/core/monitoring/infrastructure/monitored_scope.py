from uuid import UUID

from cava.core.monitoring.application.ports.monitored_scope import OpenPurchaseLists, SavedList, SavedLists
from cava.core.monitoring.application.ports.watched_product_repository import WatchedProductRepository


class CompositeMonitoredScope:
    """What a run collects for: the watched products, the saved lists and the open purchase lists (BR-MON-3)."""

    def __init__(
        self, watched_products: WatchedProductRepository, saved_lists: SavedLists, purchase_lists: OpenPurchaseLists
    ) -> None:
        self._watched_products = watched_products
        self._saved_lists = saved_lists
        self._purchase_lists = purchase_lists

    def watched_product_ids(self) -> tuple[UUID, ...]:
        return tuple(product.product_id for product in self._watched_products.list_all())

    def saved_lists(self) -> tuple[SavedList, ...]:
        return self._saved_lists.saved_lists()

    def open_purchase_list_product_ids(self) -> tuple[UUID, ...]:
        return self._purchase_lists.product_ids()
