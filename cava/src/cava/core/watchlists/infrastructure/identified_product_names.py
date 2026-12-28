from collections.abc import Mapping
from uuid import UUID

from cava.core.identification.application.ports.product_repository import ProductRepository
from cava.core.identification.domain.product import ProductId


class IdentifiedProductNames:
    def __init__(self, products: ProductRepository) -> None:
        self._products = products

    def names_of(self, product_ids: frozenset[UUID]) -> Mapping[UUID, str]:
        names: dict[UUID, str] = {}
        for product_id in product_ids:
            product = self._products.get(ProductId(product_id))
            if product is not None:
                names[product_id] = product.name
        return names
