from collections.abc import Mapping
from typing import Protocol
from uuid import UUID


class ProductNames(Protocol):
    def names_of(self, product_ids: frozenset[UUID]) -> Mapping[UUID, str]:
        """An unknown product is absent."""
        ...
