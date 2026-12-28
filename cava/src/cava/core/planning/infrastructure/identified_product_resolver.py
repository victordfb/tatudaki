from typing import Never, assert_never

from cava.core.identification.application.commands.resolve_products import (
    ProductsResolved,
    RequestedItem,
    ResolvedLine,
    ResolveProducts,
)
from cava.core.planning.application.commands.create_buy_plan import ItemIdentifiers
from cava.core.planning.application.ports.product_resolver import LineProducts
from cava.core.planning.domain.shopping_list import LineRejection
from cava.core.shared_kernel.messaging import RequestHandler
from cava.core.shared_kernel.result import Err, Ok


class IdentifiedProductResolver:
    """Translates between planning and the identification context, which holds the rules."""

    def __init__(self, resolve_products: RequestHandler[ResolveProducts, ProductsResolved, Never]) -> None:
        self._resolve_products = resolve_products

    def resolve(self, lines: tuple[tuple[ItemIdentifiers, ...], ...]) -> tuple[LineProducts, ...]:
        request = ResolveProducts(tuple(tuple(_requested_item_from(item) for item in items) for items in lines))
        match self._resolve_products.handle(request):
            case Ok(resolved):
                return tuple(_line_products_from(line) for line in resolved.lines)
            case Err(impossible):
                assert_never(impossible)


def _requested_item_from(item: ItemIdentifiers) -> RequestedItem:
    return RequestedItem(ean=item.ean, mpn=item.mpn, brand=item.brand, model=item.model)


def _line_products_from(line: ResolvedLine) -> LineProducts:
    return LineProducts(
        product_ids=tuple(str(product_id) for product_id in line.product_ids),
        created_product_ids=tuple(str(product_id) for product_id in line.created_product_ids),
        rejection=None if line.rejection is None else LineRejection(line.rejection),
        rejection_detail=line.detail,
        ignored_codes=line.ignored_codes,
    )
