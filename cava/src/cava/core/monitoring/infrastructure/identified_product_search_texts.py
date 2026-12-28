import logging
from collections.abc import Iterable
from uuid import UUID

from cava.core.identification.application.ports.product_repository import ProductRepository
from cava.core.identification.domain.product import Product, ProductId
from cava.core.monitoring.domain.product_search import search_text_of

_logger = logging.getLogger(__name__)


class IdentifiedProductSearchTexts:
    """What each source is searched with for a product Cava identified."""

    def __init__(self, products: ProductRepository) -> None:
        self._products = products

    def texts_for(self, product_ids: Iterable[UUID]) -> tuple[str, ...]:
        texts: list[str] = []
        for product_id in product_ids:
            product = self._products.get(ProductId(product_id))
            if product is None:
                _logger.warning("The product %s is watched but unknown; it is not searched", product_id)
                continue
            texts.append(_search_text_of(product))
        return tuple(texts)


def _search_text_of(product: Product) -> str:
    identifiers = product.identifiers
    brand = (
        identifiers.model.brand.text if identifiers.model else identifiers.mpn.brand.text if identifiers.mpn else None
    )
    return search_text_of(
        product.name,
        brand=brand,
        model=identifiers.model.model.text if identifiers.model else None,
        mpn=identifiers.mpn.mpn.text if identifiers.mpn else None,
        gtins=tuple(sorted(gtin.value for gtin in identifiers.gtins)),
    )
