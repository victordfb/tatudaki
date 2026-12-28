from uuid import UUID

from cava.core.monitoring.domain.watched_product import WatchedProduct


class InMemoryWatchedProductRepository:
    def __init__(self) -> None:
        self._products: dict[UUID, WatchedProduct] = {}

    def watch(self, product: WatchedProduct) -> None:
        self._products.setdefault(product.product_id, product)

    def list_all(self) -> tuple[WatchedProduct, ...]:
        return tuple(sorted(self._products.values(), key=lambda product: (product.watched_since, product.product_id)))
