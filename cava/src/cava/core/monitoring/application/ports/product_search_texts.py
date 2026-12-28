from collections.abc import Iterable
from typing import Protocol
from uuid import UUID


class ProductSearchTexts(Protocol):
    def texts_for(self, product_ids: Iterable[UUID]) -> tuple[str, ...]:
        """What each source is searched with, one text per known product, in order."""
        ...
