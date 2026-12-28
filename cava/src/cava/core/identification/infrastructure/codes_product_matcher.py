from cava.core.identification.application.ports.product_repository import ProductRepository
from cava.core.identification.domain.match_decision import Conflict, Linked, Unmatched, decide_match
from cava.core.identification.domain.product import ProductId
from cava.core.identification.domain.product_identifiers import BrandedMpn, Gtin, ProductIdentifiers


class CodesProductMatcher:
    def __init__(self, products: ProductRepository) -> None:
        self._products = products

    def match(self, identifiers: ProductIdentifiers) -> Linked | Conflict | Unmatched:
        return decide_match(self._owner_of_gtins(identifiers.gtins), self._owner_of_mpn(identifiers.mpn))

    def _owner_of_gtins(self, gtins: frozenset[Gtin]) -> ProductId | None:
        found = (self._products.find_by_gtin(gtin) for gtin in gtins)
        owners = {product.product_id for product in found if product is not None}
        if len(owners) > 1:
            raise ValueError(
                "the GTINs belong to different products: " + ", ".join(sorted(str(o.value) for o in owners))
            )
        return next(iter(owners), None)

    def _owner_of_mpn(self, mpn: BrandedMpn | None) -> ProductId | None:
        product = None if mpn is None else self._products.find_by_mpn(mpn)
        return None if product is None else product.product_id
