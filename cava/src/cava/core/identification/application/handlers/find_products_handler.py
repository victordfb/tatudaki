from typing import Never

from cava.core.identification.application.commands.resolve_products import RequestedItem
from cava.core.identification.application.handlers.item_lookup import identifiers_of, look_up_item, rejection_detail
from cava.core.identification.application.ports.product_matcher import ProductMatcher
from cava.core.identification.application.ports.product_repository import ProductRepository
from cava.core.identification.application.queries.find_products import (
    FindProducts,
    FoundLine,
    FoundProduct,
    ProductsFound,
)
from cava.core.identification.domain.item_resolution import KnownProduct, RejectedItem
from cava.core.identification.domain.product import ProductId
from cava.core.shared_kernel.result import Ok, Result


class FindProductsHandler:
    def __init__(self, products: ProductRepository, matcher: ProductMatcher) -> None:
        self._products = products
        self._matcher = matcher

    def handle(self, request: FindProducts) -> Result[ProductsFound, Never]:
        return Ok(ProductsFound(tuple(self._find_line(items) for items in request.lines)))

    def _find_line(self, items: tuple[RequestedItem, ...]) -> FoundLine:
        found: list[ProductId] = []
        for item_number, item in enumerate(items, start=1):
            identifiers = identifiers_of(item)
            match look_up_item(self._products, self._matcher, identifiers):
                case KnownProduct(product_id):
                    found.append(product_id)
                case RejectedItem() as rejected:
                    detail = rejection_detail(self._products, item_number, identifiers, rejected)
                    return FoundLine(rejection=rejected.reason.value, detail=detail)
        return FoundLine(products=tuple(self._found_product(product_id) for product_id in dict.fromkeys(found)))

    def _found_product(self, product_id: ProductId) -> FoundProduct:
        product = self._products.get(product_id)
        return FoundProduct(product_id.value, str(product_id.value) if product is None else product.name)
