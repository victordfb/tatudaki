from collections.abc import Iterable
from datetime import datetime
from typing import Protocol

from cava.core.identification.domain.product import ProductId


class ProductWatch(Protocol):
    def watch(self, product_ids: Iterable[ProductId], since: datetime) -> None:
        """Keeps the prices of the products followed; one that is already watched keeps its first date."""
        ...
