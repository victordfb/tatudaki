from typing import Never, assert_never

from cava.core.identification.application.commands.resolve_products import RequestedItem
from cava.core.identification.application.queries.find_products import FindProducts, FoundLine, ProductsFound
from cava.core.planning.application.commands.create_buy_plan import ItemIdentifiers
from cava.core.planning.application.ports.product_lookup import LookedUpLine, LookedUpProduct
from cava.core.planning.domain.shopping_list import LineRejection
from cava.core.shared_kernel.messaging import RequestHandler
from cava.core.shared_kernel.result import Err, Ok


class IdentifiedProductLookup:
    """Translates between planning and the identification context, which holds the rules; it changes nothing."""

    def __init__(self, find_products: RequestHandler[FindProducts, ProductsFound, Never]) -> None:
        self._find_products = find_products

    def find(self, lines: tuple[tuple[ItemIdentifiers, ...], ...]) -> tuple[LookedUpLine, ...]:
        request = FindProducts(tuple(tuple(_requested_item_from(item) for item in items) for items in lines))
        match self._find_products.handle(request):
            case Ok(found):
                return tuple(_looked_up_line_from(line) for line in found.lines)
            case Err(impossible):
                assert_never(impossible)


def _requested_item_from(item: ItemIdentifiers) -> RequestedItem:
    return RequestedItem(ean=item.ean, mpn=item.mpn, brand=item.brand, model=item.model)


def _looked_up_line_from(line: FoundLine) -> LookedUpLine:
    return LookedUpLine(
        products=tuple(LookedUpProduct(str(product.product_id), product.name) for product in line.products),
        rejection=None if line.rejection is None else LineRejection(line.rejection),
        rejection_detail=line.detail,
    )
