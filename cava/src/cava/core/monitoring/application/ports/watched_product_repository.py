from typing import Protocol

from cava.core.monitoring.domain.watched_product import WatchedProduct


class WatchedProductRepository(Protocol):
    def watch(self, product: WatchedProduct) -> None:
        """Does nothing when the product is already watched, so the first date stays."""
        ...

    def list_all(self) -> tuple[WatchedProduct, ...]:
        """Watched the longest first, then by product id."""
        ...
