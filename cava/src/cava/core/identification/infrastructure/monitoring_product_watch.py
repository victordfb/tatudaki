from collections.abc import Iterable
from datetime import datetime

from cava.core.identification.domain.product import ProductId
from cava.core.monitoring.application.ports.watched_product_repository import WatchedProductRepository
from cava.core.monitoring.domain.watched_product import WatchedProduct


class MonitoringProductWatch:
    """The only identification module that knows the monitoring context."""

    def __init__(self, watched_products: WatchedProductRepository) -> None:
        self._watched_products = watched_products

    def watch(self, product_ids: Iterable[ProductId], since: datetime) -> None:
        for product_id in product_ids:
            self._watched_products.watch(WatchedProduct(product_id.value, since))
